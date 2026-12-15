"""cTrader hesabı: bağlantı, yetkilendirme, token yenileme, emir / pozisyon işlemleri."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..config import Settings
from ..store import Store
from .client import CTraderError, OpenApiClient
from .messages import OpenApiMessages_pb2 as oa
from .messages import OpenApiModelMessages_pb2 as model

log = logging.getLogger("ctrader.trader")

EXE = model.ProtoOAExecutionType
TOKEN_ERRORS = {"CH_ACCESS_TOKEN_INVALID", "OA_AUTH_TOKEN_EXPIRED", "ACCOUNT_NOT_AUTHORIZED"}


class NotReady(RuntimeError):
    pass


class NeedsAuth(RuntimeError):
    pass


class LiveBlocked(RuntimeError):
    pass


@dataclass
class SymbolInfo:
    id: int
    name: str
    digits: int
    lot_size: int
    step_volume: int
    min_volume: int
    max_volume: int
    quote_asset_id: int


@dataclass
class Fill:
    position_id: int
    price: float
    volume: int
    stop_loss: float | None
    take_profit: float | None


Notify = Callable[[str], Awaitable[Any]]


class CTraderTrader:
    def __init__(self, settings: Settings, store: Store, notify: Notify | None = None):
        self.s = settings
        self.store = store
        self.notify = notify
        self.client: OpenApiClient | None = None
        self.account_id: int | None = None
        self.trader_login: int | None = None
        self.is_live = False
        self.money_digits = 2
        self.deposit_asset_id: int | None = None
        self._light: dict[str, Any] = {}
        self._symbols: dict[int, SymbolInfo] = {}
        self.ready = asyncio.Event()
        self.status = "başlamadı"
        self._stop = False
        self._auth_warned = False

    # ── Token'lar ─────────────────────────────────────────────────────────
    @property
    def access_token(self) -> str:
        return self.store.tokens.get("access") or self.s.access_token

    @property
    def refresh_token(self) -> str:
        return self.store.tokens.get("refresh") or self.s.refresh_token

    async def _refresh(self) -> None:
        assert self.client is not None
        if not self.refresh_token:
            raise NeedsAuth("refresh token yok")
        res = await self.client.request(oa.ProtoOARefreshTokenReq(refreshToken=self.refresh_token))
        self.store.set_tokens(res.accessToken, res.refreshToken)
        log.info("cTrader access token yenilendi")

    # ── Bağlantı döngüsü ─────────────────────────────────────────────────
    async def run_forever(self) -> None:
        delay = 5
        while not self._stop:
            try:
                await self._connect_and_auth()
                delay = 5
                assert self.client is not None
                await self.client.closed.wait()
                self.status = "bağlantı koptu, yeniden bağlanıyor"
            except asyncio.CancelledError:
                raise
            except NeedsAuth as exc:
                self.status = f"yetki gerekli: {exc}"
                if not self._auth_warned and self.notify:
                    self._auth_warned = True
                    await self.notify("⚠️ cTrader yetkisi gerekli. Kurulum rehberindeki "
                                      "'cTrader bağlantısı' adımını yapın (/ctrader/login).")
                delay = 60
            except LiveBlocked as exc:
                self.status = f"durduruldu: {exc}"
                log.error("%s", exc)
                if self.notify:
                    await self.notify(f"⛔ cTrader: {exc}")
                return
            except Exception as exc:  # noqa: BLE001
                self.status = f"hata: {type(exc).__name__}: {exc}"
                log.warning("cTrader bağlantı hatası: %s", self.status)
            finally:
                self.ready.clear()
                if self.client is not None:
                    await self.client.close()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 120)

    async def stop(self) -> None:
        self._stop = True
        if self.client is not None:
            await self.client.close()

    async def _connect_and_auth(self) -> None:
        if not self.s.ctrader_ready:
            raise NeedsAuth("CTRADER_CLIENT_ID / CTRADER_CLIENT_SECRET eksik")
        self.status = "bağlanıyor"
        self.client = OpenApiClient(self.s.ctrader_host, on_event=self._on_event)
        await self.client.connect()
        await self.client.request(oa.ProtoOAApplicationAuthReq(clientId=self.s.client_id,
                                                               clientSecret=self.s.client_secret))
        if not self.access_token:
            raise NeedsAuth("access token yok")
        try:
            accounts = await self.client.request(
                oa.ProtoOAGetAccountListByAccessTokenReq(accessToken=self.access_token))
        except CTraderError as exc:
            if exc.code not in TOKEN_ERRORS:
                raise
            await self._refresh()
            accounts = await self.client.request(
                oa.ProtoOAGetAccountListByAccessTokenReq(accessToken=self.access_token))
        acc = self._pick_account(list(accounts.ctidTraderAccount))
        self.account_id = int(acc.ctidTraderAccountId)
        self.trader_login = int(acc.traderLogin) if acc.HasField("traderLogin") else None
        self.is_live = bool(acc.isLive)
        try:
            await self.client.request(oa.ProtoOAAccountAuthReq(ctidTraderAccountId=self.account_id,
                                                               accessToken=self.access_token))
        except CTraderError as exc:
            if exc.code not in TOKEN_ERRORS:
                raise
            await self._refresh()
            await self.client.request(oa.ProtoOAAccountAuthReq(ctidTraderAccountId=self.account_id,
                                                               accessToken=self.access_token))
        res = await self.client.request(oa.ProtoOATraderReq(ctidTraderAccountId=self.account_id))
        self.money_digits = int(res.trader.moneyDigits) if res.trader.HasField("moneyDigits") else 2
        self.deposit_asset_id = int(res.trader.depositAssetId)
        syms = await self.client.request(oa.ProtoOASymbolsListReq(ctidTraderAccountId=self.account_id))
        self._light = {s.symbolName.upper(): s for s in syms.symbol}
        self._symbols.clear()
        self.ready.set()
        self._auth_warned = False
        self.status = f"bağlı ({'CANLI' if self.is_live else 'DEMO'} {self.trader_login or self.account_id})"
        log.info("cTrader hazır: %s", self.status)
        if self.needs_arm and self.notify:
            try:
                bal = f"{await self.balance():,.2f}"
            except Exception:  # noqa: BLE001
                bal = "?"
            await self.notify(f"🔐 CANLI cTrader hesabı bağlandı: {self.trader_login} • bakiye {bal}\n"
                              "İlk işlemden önce onay gerekir: tarayıcıda "
                              "/ctrader/arm/&lt;WEBHOOK_TOKEN&gt; adresini açın. "
                              "Onay gelene kadar sinyaller yalnız Telegram'a gider.")

    @property
    def needs_arm(self) -> bool:
        """Durdurulduysa ya da canlı hesap numarası onaylanmadıysa yeni işlem açılmaz."""
        if self.store.paused:
            return True
        return bool(self.is_live and self.store.armed_login != self.trader_login)

    def _pick_account(self, accounts: list[Any]) -> Any:
        want_live = self.s.ctrader_env == "live"
        if want_live and not self.s.account_id:
            logins = ", ".join(f"{a.traderLogin}({'canlı' if a.isLive else 'demo'})" for a in accounts)
            raise NeedsAuth(f"canlı modda CTRADER_ACCOUNT_ID zorunlu. Hesaplar: {logins}")
        if self.s.account_id:
            match = [a for a in accounts if self.s.account_id in (int(a.ctidTraderAccountId), int(a.traderLogin))]
            if not match:
                raise NeedsAuth(f"CTRADER_ACCOUNT_ID {self.s.account_id} bu token'da yok")
            acc = match[0]
        else:
            same_env = [a for a in accounts if bool(a.isLive) == want_live]  # yalnız demo
            if len(same_env) != 1:
                logins = ", ".join(f"{a.traderLogin}({'canlı' if a.isLive else 'demo'})" for a in accounts)
                raise NeedsAuth(f"hesap seçilemedi; CTRADER_ACCOUNT_ID girin. Hesaplar: {logins}")
            acc = same_env[0]
        if bool(acc.isLive) != want_live:
            raise NeedsAuth("hesap türü CTRADER_ENV ile uyuşmuyor (demo / live)")
        if acc.isLive and not self.s.allow_live:
            raise LiveBlocked("seçilen hesap CANLI; CTRADER_ALLOW_LIVE=true olmadan işlem yapılmaz")
        return acc

    async def _on_event(self, msg: Any) -> None:
        if isinstance(msg, (oa.ProtoOAAccountsTokenInvalidatedEvent, oa.ProtoOAClientDisconnectEvent,
                            oa.ProtoOAAccountDisconnectEvent)):
            # Yeniden bağlanınca token hatası alınırsa refresh token ile yenilenir
            log.warning("cTrader bağlantı olayı: %s", type(msg).__name__)
            if self.client is not None:
                await self.client.close()
            return
        if isinstance(msg, oa.ProtoOAExecutionEvent) and msg.HasField("deal"):
            deal = msg.deal
            pos = msg.position if msg.HasField("position") else None
            if (deal.HasField("closePositionDetail") and pos is not None
                    and pos.tradeData.label == self.s.label and self.notify):
                d = deal.closePositionDetail
                md = d.moneyDigits if d.HasField("moneyDigits") else self.money_digits
                pnl = (d.grossProfit + d.swap + d.commission) / 10 ** md
                closed = "tamamen" if pos.positionStatus == model.POSITION_STATUS_CLOSED else "kısmen"
                await self.notify(f"💼 cTrader pozisyon {closed} kapandı • #{pos.positionId} "
                                  f"{pos.tradeData.comment} • fiyat {deal.executionPrice} • K/Z {pnl:+.2f}")

    # ── Sorgular ─────────────────────────────────────────────────────────
    async def _ready(self) -> OpenApiClient:
        try:
            await asyncio.wait_for(self.ready.wait(), 10)
        except asyncio.TimeoutError as exc:
            raise NotReady(f"cTrader hazır değil ({self.status})") from exc
        assert self.client is not None
        return self.client

    async def balance(self) -> float:
        c = await self._ready()
        res = await c.request(oa.ProtoOATraderReq(ctidTraderAccountId=self.account_id))
        md = int(res.trader.moneyDigits) if res.trader.HasField("moneyDigits") else self.money_digits
        return res.trader.balance / 10 ** md

    async def symbol(self, name: str) -> SymbolInfo:
        c = await self._ready()
        light = self._light.get(name.upper())
        if light is None:
            raise CTraderError("SYMBOL_NOT_FOUND", f"cTrader'da '{name}' sembolü yok")
        sid = int(light.symbolId)
        if sid not in self._symbols:
            res = await c.request(oa.ProtoOASymbolByIdReq(ctidTraderAccountId=self.account_id, symbolId=[sid]))
            if not res.symbol:
                raise CTraderError("SYMBOL_NOT_FOUND", name)
            s = res.symbol[0]
            self._symbols[sid] = SymbolInfo(
                id=sid, name=light.symbolName, digits=int(s.digits), lot_size=int(s.lotSize),
                step_volume=int(s.stepVolume), min_volume=int(s.minVolume), max_volume=int(s.maxVolume),
                quote_asset_id=int(light.quoteAssetId))
        return self._symbols[sid]

    async def trendbars(self, symbol_id: int, period: str, from_ms: int, to_ms: int) -> list[tuple]:
        """Mumlar: (açılış zamanı s, açılış, yüksek, düşük, kapanış, tick hacmi), eskiden yeniye."""
        c = await self._ready()
        res = await c.request(oa.ProtoOAGetTrendbarsReq(
            ctidTraderAccountId=self.account_id, symbolId=symbol_id, period=model.ProtoOATrendbarPeriod.Value(period),
            fromTimestamp=int(from_ms), toTimestamp=int(to_ms)), timeout=30)
        out = []
        for b in res.trendbar:
            low = b.low / 100000.0
            out.append((int(b.utcTimestampInMinutes) * 60, low + b.deltaOpen / 100000.0, low + b.deltaHigh / 100000.0,
                        low, low + b.deltaClose / 100000.0, float(b.volume)))
        out.sort()
        return out

    async def positions(self) -> list[Any]:
        c = await self._ready()
        res = await c.request(oa.ProtoOAReconcileReq(ctidTraderAccountId=self.account_id))
        return [p for p in res.position if p.tradeData.label == self.s.label]

    async def find_position(self, position_id: int) -> Any | None:
        for p in await self.positions():
            if int(p.positionId) == int(position_id):
                return p
        return None

    # ── Emirler ──────────────────────────────────────────────────────────
    async def market_order(self, sym: SymbolInfo, direction: int, volume: int, rel_sl: int, rel_tp: int,
                           comment: str, client_order_id: str) -> Fill:
        c = await self._ready()
        req = oa.ProtoOANewOrderReq(
            ctidTraderAccountId=self.account_id, symbolId=sym.id, orderType=model.MARKET,
            tradeSide=model.BUY if direction == 1 else model.SELL, volume=volume,
            relativeStopLoss=rel_sl, relativeTakeProfit=rel_tp, label=self.s.label,
            comment=comment[:100], clientOrderId=client_order_id[:50])
        done = {EXE.Value("ORDER_FILLED"), EXE.Value("ORDER_REJECTED"), EXE.Value("ORDER_CANCELLED"),
                EXE.Value("ORDER_EXPIRED")}
        try:
            ev = await c.request(req, timeout=20, until=lambda m: isinstance(m, oa.ProtoOAExecutionEvent)
                                 and m.executionType in done)
        except asyncio.TimeoutError:
            # Yanıt kaçtıysa pozisyonu yorumdan bul
            for p in await self.positions():
                if p.tradeData.comment == comment[:100]:
                    return self._fill(p)
            raise
        if ev.executionType != EXE.Value("ORDER_FILLED"):
            raise CTraderError(EXE.Name(ev.executionType), "emir doldurulmadı")
        return self._fill(ev.position)

    @staticmethod
    def _fill(p: Any) -> Fill:
        return Fill(position_id=int(p.positionId), price=float(p.price), volume=int(p.tradeData.volume),
                    stop_loss=float(p.stopLoss) if p.HasField("stopLoss") else None,
                    take_profit=float(p.takeProfit) if p.HasField("takeProfit") else None)

    async def amend_sltp(self, position_id: int, stop_loss: float | None, take_profit: float | None) -> None:
        c = await self._ready()
        req = oa.ProtoOAAmendPositionSLTPReq(ctidTraderAccountId=self.account_id, positionId=position_id)
        if stop_loss is not None:
            req.stopLoss = stop_loss
        if take_profit is not None:
            req.takeProfit = take_profit
        try:
            await c.request(req, timeout=15, until=lambda m: isinstance(m, oa.ProtoOAExecutionEvent))
        except asyncio.TimeoutError:
            log.warning("SL/TP değişikliği için yanıt gelmedi (pozisyon %s)", position_id)

    async def close_position(self, position_id: int, volume: int) -> None:
        c = await self._ready()
        req = oa.ProtoOAClosePositionReq(ctidTraderAccountId=self.account_id, positionId=position_id, volume=volume)
        try:
            await c.request(req, timeout=20, until=lambda m: isinstance(m, oa.ProtoOAExecutionEvent)
                            and m.executionType == EXE.Value("ORDER_FILLED"))
        except asyncio.TimeoutError:
            log.warning("Kapanış yanıtı gelmedi (pozisyon %s)", position_id)
