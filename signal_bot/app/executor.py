"""Alarm -> Telegram + cTrader akışı.

entry: Telegram sinyali; EXECUTE açıksa risk kontrolü, hacim hesabı ve piyasa emri (SL + TP3).
open: (3.4) giriş kesinleşti (sonraki açılış). Emir zaten dolum fiyatındadır ve SL / TP dolumdan R mesafesiyle
      verildiği için değişiklik gerekmez; yalnız Telegram bilgisi.
tp1/tp2: Telegram; modele göre kısmi kapanış (C 33/33, D 25/25) ve stop güncellemesi
         (göstergenin bildirdiği yeni stop, TradingView ile cTrader fiyat farkı kadar kaydırılarak).
exit: Telegram sonucu; pozisyon hâlâ açıksa kalan kapatılır.

TradingView ile cTrader fiyatı farklı olabilir (ör. BTCUSDT ile BITCOIN). Bu yüzden SL / TP
mutlak fiyatla değil, sinyalin R mesafesiyle (relativeStopLoss / relativeTakeProfit) verilir.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from . import telegram as tg
from .config import Settings
from .journal import Journal
from .ctrader.client import CTraderError
from .risk import PARTIALS, check_new_trade, partial_volume, relative_points, round_price, volume_for_risk
from .signals import Signal
from .store import Store

log = logging.getLogger("executor")


class Executor:
    def __init__(self, settings: Settings, store: Store, telegram: tg.Telegram, trader: Any | None,
                 journal: Journal | None = None):
        self.s = settings
        self.store = store
        self.journal = journal
        self.tg = telegram
        self.trader = trader
        self.queue: asyncio.Queue[Signal] = asyncio.Queue()
        self.last_result = ""

    @property
    def trading(self) -> bool:
        return bool(self.s.execute and self.trader is not None)

    async def worker(self) -> None:
        """Alarmlar sırayla işlenir (giriş ile çıkış aynı anda gelirse karışmaz)."""
        while True:
            sig = await self.queue.get()
            try:
                self.last_result = await self.handle(sig)
            except Exception as exc:  # noqa: BLE001
                log.exception("Alarm işlenemedi")
                await self.tg.send(f"⚠️ Alarm işlenemedi ({sig.event} #{sig.id}): {type(exc).__name__}")
            finally:
                self.queue.task_done()

    async def handle(self, sig: Signal) -> str:
        if sig.event == "test":
            mode = "işlem AÇIK" if self.trading else "yalnız sinyal"
            await self.tg.send(f"🔔 IMPERION sinyal servisi çalışıyor • {mode}")
            return "test"
        if self.store.seen(sig.key):
            log.info("Tekrarlanan alarm atlandı: %s", sig.key)
            return "tekrar"
        self.store.mark(sig.key)
        if self.journal is not None:
            self.journal.add(sig, "engine" if sig.native else "tv")
        if self.s.allowed_tf and sig.tf not in self.s.allowed_tf:
            log.info("Periyot izinli değil (%s): %s", sig.tf, sig.key)
            return "periyot"
        if sig.event == "entry":
            return await self._entry(sig)
        if sig.event == "open":
            info = self.store.positions.get(sig.id)
            note = ("\nℹ️ cTrader pozisyonu dolum fiyatında; SL / TP dolumdan aynı R mesafesinde." if info is not None
                    else "")
            await self.tg.send(tg.format_open(sig) + note)
            return "open"
        if sig.event in ("tp1", "tp2"):
            return await self._target(sig)
        return await self._exit(sig)

    # ── Giriş ────────────────────────────────────────────────────────────
    async def _entry(self, sig: Signal) -> str:
        text = tg.format_entry(sig)
        if not self.trading:
            await self.tg.send(text + "\n\nℹ️ Otomatik işlem kapalı (yalnız sinyal).")
            return "sinyal"
        if getattr(self.trader, "needs_arm", False):
            await self.tg.send(text + "\n\n⏸ Canlı hesap onayı bekleniyor (/ctrader/arm): işlem açılmadı.")
            return "onay bekleniyor"
        try:
            note = await self._open(sig)
        except CTraderError as exc:
            note = f"⛔ cTrader emri reddedildi: {exc.code} {exc.description}".strip()
        except Exception as exc:  # noqa: BLE001
            log.exception("Emir hatası")
            note = f"⛔ İşlem açılamadı: {type(exc).__name__}: {exc}"
        await self.tg.send(text + "\n\n" + note)
        return note

    async def _open(self, sig: Signal) -> str:
        assert self.trader is not None
        name = sig.ticker if sig.native else self.s.symbol_map.get(sig.ticker)
        if not name:
            return f"⏭ {sig.ticker} için cTrader sembolü tanımlı değil (SYMBOL_MAP)."
        if sig.id in self.store.positions:
            return "⏭ Bu sinyal için zaten pozisyon var."
        sym = await self.trader.symbol(name)
        if self.trader.deposit_asset_id is not None and sym.quote_asset_id != self.trader.deposit_asset_id:
            return f"⏭ {name}: kotasyon para birimi hesap para biriminden farklı; risk hesabı desteklenmiyor."
        balance = await self.trader.balance()
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        day_start = self.store.day_start(day, balance)
        live = await self.trader.positions()
        live_ids = {int(p.positionId) for p in live}
        # Broker tarafında (SL / TP) kapanmış kayıtları temizle
        for sid, info in list(self.store.positions.items()):
            if int(info["position_id"]) not in live_ids:
                self.store.drop_position(sid)
        open_risk = sum(float(i.get("risk_money", 0)) for i in self.store.positions.values())
        sl_dist = abs(sig.entry - sig.sl)
        tp_dist = abs(sig.tp3 - sig.entry)
        risk_money = balance * self.s.risk_pct / 100
        volume = volume_for_risk(risk_money, sl_dist, sym.step_volume, sym.min_volume, sym.max_volume)
        if volume == 0:
            return (f"⏭ Hacim çok küçük: %{self.s.risk_pct:g} risk ({risk_money:.2f}) ile en küçük hacim "
                    f"bile riski aşıyor (SL mesafesi {sl_dist:g}).")
        actual_risk = volume / 100 * sl_dist
        chk = check_new_trade(balance, day_start, len(live), open_risk, actual_risk, self.s.risk_pct,
                              self.s.daily_loss_pct, self.s.max_total_risk_pct, self.s.max_positions)
        if not chk.ok:
            return f"⏭ İşlem açılmadı: {chk.reason}."
        rel_sl = relative_points(sl_dist, sym.digits)
        rel_tp = relative_points(tp_dist, sym.digits)
        fill = await self.trader.market_order(sym, sig.direction, volume, rel_sl, rel_tp,
                                              comment=sig.id, client_order_id=f"{self.s.label}-{sig.id}")
        offset = 0.0 if sig.native else fill.price - sig.entry
        self.store.put_position(sig.id, {
            "position_id": fill.position_id, "symbol": name, "symbol_id": sym.id, "direction": sig.direction,
            "initial_volume": fill.volume, "volume": fill.volume, "offset": offset, "risk_money": actual_risk,
            "model": sig.model_code, "entry": fill.price, "sl": fill.stop_loss, "tp": fill.take_profit,
            "digits": sym.digits, "step": sym.step_volume, "min_volume": sym.min_volume,
        })
        lots = fill.volume / sym.lot_size if sym.lot_size else fill.volume / 100
        return (f"✅ cTrader: {name} {'BUY' if sig.direction == 1 else 'SELL'} {lots:g} lot @ {fill.price:g}\n"
                f"SL {fill.stop_loss if fill.stop_loss is not None else '—'} • TP {fill.take_profit if fill.take_profit is not None else '—'}"
                f" • risk {actual_risk:.2f} (%{actual_risk / balance * 100:.2f})")

    # ── Hedefler ─────────────────────────────────────────────────────────
    async def _target(self, sig: Signal) -> str:
        text = tg.format_tp(sig)
        info = self.store.positions.get(sig.id)
        if not self.trading or info is None:
            await self.tg.send(text)
            return "tp"
        notes: list[str] = []
        try:
            pos = await self.trader.find_position(info["position_id"])
            if pos is None:
                self.store.drop_position(sig.id)
                notes.append("ℹ️ cTrader pozisyonu zaten kapanmış.")
            else:
                remaining = int(pos.tradeData.volume)
                # TP1 ve TP2 aynı mumda vurulursa gösterge yalnız "tp2" gönderir: iki pay birlikte kapanır.
                done = set(info.get("tp_done", []))
                levels = ["tp1"] if sig.event == "tp1" else ["tp1", "tp2"]
                todo = [lv for lv in levels if lv not in done]
                fracs = PARTIALS.get(info["model"], (0.0, 0.0))
                frac = sum(fracs[0 if lv == "tp1" else 1] for lv in todo)
                part = partial_volume(int(info["initial_volume"]), frac, remaining, int(info["step"]),
                                      int(info["min_volume"]))
                if part > 0:
                    await self.trader.close_position(info["position_id"], part)
                    remaining -= part
                    notes.append(f"✂️ Kısmi kapanış: %{frac * 100:.0f}")
                info["tp_done"] = sorted(done | set(todo))
                new_sl = self._shifted_stop(sig, info, pos)
                if new_sl is not None:
                    tp = float(pos.takeProfit) if pos.HasField("takeProfit") else None
                    await self.trader.amend_sltp(info["position_id"], new_sl, tp)
                    info["sl"] = new_sl
                    notes.append(f"🛡 Stop güncellendi: {new_sl:g}")
                info["volume"] = remaining
                self.store.put_position(sig.id, info)
        except Exception as exc:  # noqa: BLE001
            log.exception("Hedef işlemi hatası")
            notes.append(f"⚠️ cTrader güncellenemedi: {type(exc).__name__}")
        await self.tg.send(text + ("\n\n" + "\n".join(notes) if notes else ""))
        return "tp"

    @staticmethod
    def _shifted_stop(sig: Signal, info: dict, pos: Any) -> float | None:
        """Göstergenin yeni stopunu cTrader fiyatına taşır; yalnızca stop lehe değişiyorsa döner."""
        if sig.sl is None:
            return None
        # Fark, olaydaki plan girişine göre alınır: gösterge girişi sonraki açılışa taşır (entryNext),
        # pozisyon ise gerçek dolum fiyatındadır. Böylece stop, dolum fiyatına göre aynı R'de kalır.
        if sig.entry is not None and info.get("entry") is not None:
            offset = float(info["entry"]) - sig.entry
        else:
            offset = float(info.get("offset", 0.0))
        cand = round_price(sig.sl + offset, int(info.get("digits", 2)))
        cur = float(pos.stopLoss) if pos.HasField("stopLoss") else None
        d = int(info["direction"])
        if cur is not None and d * (cand - cur) <= 0:
            return None
        return cand

    # ── Çıkış ────────────────────────────────────────────────────────────
    async def _exit(self, sig: Signal) -> str:
        text = tg.format_exit(sig)
        info = self.store.positions.get(sig.id)
        if self.trading and info is not None:
            try:
                pos = await self.trader.find_position(info["position_id"])
                if pos is not None:
                    await self.trader.close_position(info["position_id"], int(pos.tradeData.volume))
                    text += "\n\n🔒 cTrader pozisyonu kapatıldı."
                else:
                    text += "\n\nℹ️ cTrader pozisyonu zaten kapanmıştı (SL / TP)."
                self.store.drop_position(sig.id)
            except Exception as exc:  # noqa: BLE001
                log.exception("Kapanış hatası")
                text += f"\n\n⚠️ cTrader pozisyonu kapatılamadı: {type(exc).__name__}. Elle kontrol edin."
        await self.tg.send(text)
        return "exit"
