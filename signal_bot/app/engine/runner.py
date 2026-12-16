"""TradingView'siz çalışma: cTrader mumlarıyla saat başı sinyal üretir ve emir kuyruğuna verir."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..signals import Signal
from .indicator import Bar, Params, model_name, run

log = logging.getLogger("engine")

PERIOD_SEC = {"M5": 300, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800}
DAY = 86400
CHUNK = 30 * DAY  # cTrader tek istekte en çok ~30 günlük aralık verir
CHUNKS = {"M5": 7 * DAY}  # 5 dakikalıkta daha kısa parçalar (yanıt başına mum sınırı)


@dataclass
class SymbolCfg:
    name: str  # cTrader sembol adı
    asset: str  # crypto | nas | other (seans kuralı)


def parse_symbols(raw: str) -> list[SymbolCfg]:
    out = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        name, _, asset = part.partition(":")
        out.append(SymbolCfg(name.strip(), (asset or "other").strip().lower()))
    return out


class Engine:
    def __init__(self, trader: Any, symbols: list[SymbolCfg], enqueue: Callable[[Signal], Awaitable[None]],
                 notify: Callable[[str], Awaitable[Any]] | None = None, params: Params | None = None,
                 window: int = 2000, max_age: int = 900):
        self.trader = trader
        self.symbols = symbols
        self.enqueue = enqueue
        self.notify = notify
        self.p = params or Params()
        self.window = window  # motorun baştan hesapladığı 1 saatlik mum sayısı
        self.max_age = max_age  # kapanıştan bu kadar saniye sonra gelen sinyal işleme alınmaz (yeniden başlatma)
        self.cache: dict[tuple[str, str], dict[int, tuple]] = {}
        self.done: dict[str, int] = {}
        self.status: dict[str, dict] = {}
        self._announced = False
        self.pause = 0.3  # istekler arası bekleme (sn)

    # ── Veri ────────────────────────────────────────────────────────────────
    async def _fetch(self, sid: int, period: str, start: int, end: int) -> dict[int, tuple]:
        """[start, end] (saniye) aralığını 30 günlük parçalarla, yeniden eskiye çeker."""
        out: dict[int, tuple] = {}
        to = end
        while to > start:
            frm = max(start, to - CHUNKS.get(period, CHUNK))
            bars = await self.trader.trendbars(sid, period, frm * 1000, to * 1000)
            for b in bars:
                out[b[0]] = b
            first = bars[0][0] if bars else None
            # Yanıt kırpıldıysa (ilk mum aralığın başından çok sonra) kalanı ister; to her adımda küçülür
            to = first if first is not None and frm + PERIOD_SEC[period] < first < to else frm
            await asyncio.sleep(self.pause)  # geçmiş veri istek sınırı
        return out

    async def _bars(self, name: str, sid: int, period: str, start: int, now: int) -> list[Bar]:
        key = (name, period)
        cache = self.cache.get(key)
        if not cache or min(cache) > start + PERIOD_SEC[period] * 2:
            cache = await self._fetch(sid, period, start, now)
        else:
            cache.update(await self._fetch(sid, period, max(cache) - PERIOD_SEC[period], now))
        cache = {t: b for t, b in cache.items() if t >= start}
        self.cache[key] = cache
        return [Bar(*cache[t]) for t in sorted(cache)]

    # ── Döngü ───────────────────────────────────────────────────────────────
    async def run_forever(self) -> None:
        while True:
            try:
                await self.trader.ready.wait()
            except asyncio.CancelledError:
                raise
            for s in self.symbols:
                try:
                    await self.check(s)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 — bir sembolün hatası diğerlerini durdurmaz
                    log.warning("Motor hatası (%s): %s: %s", s.name, type(exc).__name__, exc)
                    self.status.setdefault(s.name, {})["error"] = f"{type(exc).__name__}: {exc}"[:200]
            await asyncio.sleep(20)

    async def check(self, s: SymbolCfg, now: int | None = None) -> list[Signal]:
        now = int(now or time.time())
        tf = PERIOD_SEC["H1"]
        last_close = now - now % tf  # son kapanmış 1 saatlik mumun kapanış anı
        target = last_close - tf
        if now - last_close < 8 or self.done.get(s.name, 0) >= target:
            return []
        info = await self.trader.symbol(s.name)
        tick = 10.0 ** -info.digits
        start = target - int(self.window * tf * 1.6)  # hafta sonu ve seans boşlukları için pay
        h1 = [b for b in await self._bars(s.name, info.id, "H1", start, now) if b.t + tf <= now]
        if not h1 or h1[-1].t < target:
            # Piyasa kapalı / mum henüz gelmedi: bir sonraki turda tekrar denenir (yalnız piyasa kapalıysa işaretle)
            if h1 and now - last_close > 300:
                self.done[s.name] = target
            return []
        h1 = h1[-self.window:]
        first = h1[0].t
        try:
            m5 = [b for b in await self._bars(s.name, info.id, "M5", first, now) if b.t + 300 <= now]
        except Exception as exc:  # noqa: BLE001 — 5 dk veri yoksa delta mum tahminine (CLV) düşer
            log.warning("%s: 5 dakikalık veri alınamadı (%s), delta tahmini kullanılacak", s.name, exc)
            m5 = []
        h4 = await self._bars(s.name, info.id, "H4", first - 300 * PERIOD_SEC["H4"], now)
        d1 = await self._bars(s.name, info.id, "D1", first - 250 * DAY, now)
        w1 = await self._bars(s.name, info.id, "W1", first - 120 * PERIOD_SEC["W1"], now)
        res = await asyncio.to_thread(run, h1, m5, [h4, d1, w1], tick, s.asset, self.p)
        self.done[s.name] = target
        self.status[s.name] = {**res.last, "bars": len(h1), "m5": len(m5)}
        out = []
        fresh = now - (target + tf) <= self.max_age
        for e in res.events:
            if e.t != target:
                continue
            if not fresh:
                log.info("Eski sinyal atlandı: %s %s", s.name, e.kind)
                continue
            sig = Signal(event=e.kind, id=f"{s.name}-60-{e.plan_t}", symbol=f"CTRADER:{s.name}", tf="60",
                         direction=e.dir, model=model_name(self.p.exit_model), setup=e.setup, regime=e.regime,
                         score=e.score, data=e.data, entry=e.entry, sl=e.sl, tp1=e.tp1, tp2=e.tp2, tp3=e.tp3,
                         remaining=e.remaining, reason=e.reason, r_gross=e.r_gross, time=e.t_close, version="py-3.4",
                         native=True, stage=e.stage, plan_time=e.plan_t * 1000, hits=e.hits, reached=e.reached,
                         gap_fill=e.gap_fill, ambiguous=e.ambiguous, tags=e.tags, trend_age=e.trend_age,
                         trend_med=e.trend_med, dvol=e.dvol, cand_n=e.cand_n, src_bar=e.src_bar, src_20=e.src_20,
                         delta_bypass=e.delta_bypass)
            out.append(sig)
            await self.enqueue(sig)
        log.info("%s: %d mum, son kapanış %s, olay %d", s.name, len(h1), res.last.get("close"), len(out))
        if not self._announced and self.notify and len(self.status) == len(self.symbols):
            self._announced = True
            await self.notify("📡 IMPERION motoru çalışıyor (TradingView'siz, cTrader verisi) • "
                              + ", ".join(self.status) + " • 1 saatlik")
        return out
