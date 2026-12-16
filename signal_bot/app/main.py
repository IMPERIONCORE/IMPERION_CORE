"""IMPERION sinyal servisi: TradingView webhook -> Telegram + cTrader."""
from __future__ import annotations

import asyncio
import logging
import secrets
import html
import time
from contextlib import asynccontextmanager
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import audit as audit_mod
from .config import load_settings
from .executor import Executor
from .journal import Journal
from .signals import SignalError, parse_alert
from .store import Store
from .telegram import Telegram

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")
# httpx istek URL'sini loglar; Telegram URL'si bot token'ını içerir
logging.getLogger("httpx").setLevel(logging.WARNING)

AUTH_URI = "https://openapi.ctrader.com/apps/auth"
TOKEN_URI = "https://openapi.ctrader.com/apps/token"

settings = load_settings()
store = Store(settings.data_dir)
telegram = Telegram(settings.telegram_token, settings.telegram_chat_id)
trader = None
if settings.execute or settings.engine:
    from .ctrader.trader import CTraderTrader

    trader = CTraderTrader(settings, store, notify=telegram.send)
journal = Journal(settings.data_dir)
executor = Executor(settings, store, telegram, trader, journal)
engine = None
if settings.engine and trader is not None:
    from .engine.indicator import Params
    from .engine.runner import Engine, parse_symbols

    engine = Engine(trader, parse_symbols(settings.engine_symbols), executor.queue.put, notify=telegram.send,
                    params=Params(exit_model=settings.exit_model, session=settings.session_filter),
                    window=settings.engine_window)
_login = {"until": 0.0}


@asynccontextmanager
async def lifespan(app: FastAPI):
    for p in settings.problems():
        log.warning("Ayar uyarısı: %s", p)
    tasks = [asyncio.create_task(executor.worker(), name="executor")]
    if trader is not None:
        tasks.append(asyncio.create_task(trader.run_forever(), name="ctrader"))
    if engine is not None:
        tasks.append(asyncio.create_task(engine.run_forever(), name="engine"))
    log.info("Servis başladı • işlem: %s • ortam: %s", "AÇIK" if executor.trading else "kapalı",
             settings.ctrader_env)
    yield
    if trader is not None:
        await trader.stop()
    for t in tasks:
        t.cancel()
    await telegram.aclose()


app = FastAPI(title="IMPERION Signal Bot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def _check(token: str) -> None:
    if len(settings.webhook_token) < 16 or not secrets.compare_digest(token, settings.webhook_token):
        raise HTTPException(status_code=404)


@app.get("/")
@app.get("/health")
async def health() -> dict:
    # Herkese açık: hesap bilgisi içermez (ayrıntı /status/{token} altında)
    return {"status": "ok", "execute": executor.trading,
            "ctrader_ready": bool(trader is not None and trader.ready.is_set()),
            "telegram": telegram.enabled}


@app.post("/webhook/{token}")
async def webhook(token: str, request: Request) -> JSONResponse:
    _check(token)
    body = await request.body()
    if len(body) > 16_384:
        raise HTTPException(status_code=413)
    try:
        sig = parse_alert(body)
    except SignalError as exc:
        log.warning("Geçersiz alarm: %s", exc)
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    # TradingView birkaç saniye içinde yanıt bekler: işlem kuyrukta yapılır
    await executor.queue.put(sig)
    return JSONResponse({"ok": True, "queued": sig.key})


@app.post("/paper/{token}")
async def paper(token: str, request: Request) -> JSONResponse:
    """Kâğıt alarm: TradingView JSON alarmı yalnız deftere yazılır (Telegram yok, emir yok).

    Motorun işlem yaptığı sembollerde TradingView alarmını /webhook yerine buraya bağlayın: çift işlem olmaz,
    /audit eşleşme denetimi iki kaynağı karşılaştırır.
    """
    _check(token)
    body = await request.body()
    if len(body) > 16_384:
        raise HTTPException(status_code=413)
    try:
        sig = parse_alert(body)
    except SignalError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    key = "paper|" + sig.key
    if sig.event != "test" and not store.seen(key):
        store.mark(key)
        journal.add(sig, "paper")
    return JSONResponse({"ok": True, "paper": sig.key})


@app.get("/audit/{token}")
async def audit_view(token: str, min_plans: int = audit_mod.MIN_PLANS) -> dict:
    """Alarm eşleşme denetimi: plan bütünlüğü ve TradingView ↔ motor eşleşmesi (en az 30 tamamlanmış plan)."""
    _check(token)
    rep = audit_mod.audit(list(journal), settings.symbol_map, max(1, min(500, min_plans)))
    rep["summary"] = audit_mod.summary(rep)
    return rep


@app.get("/status/{token}")
async def status(token: str) -> dict:
    _check(token)
    out = {"execute": executor.trading, "ctrader": trader.status if trader is not None else "kapalı",
           "armed_login": store.armed_login, "engine": engine.status if engine else None,
           "positions": store.positions, "day": store.data.get("day"), "last_result": executor.last_result}
    return out


# ── Canlı hesap onayı ve acil durdurma ───────────────────────────────────────
@app.get("/ctrader/arm/{token}", response_class=HTMLResponse)
async def ctrader_arm(token: str) -> HTMLResponse:
    _check(token)
    if trader is None or not trader.ready.is_set() or not trader.trader_login:
        return HTMLResponse("<h3>cTrader bağlı değil. Önce /ctrader/login adımını yapın.</h3>", status_code=409)
    store.set_armed(trader.trader_login)
    kind = "CANLI" if trader.is_live else "DEMO"
    await telegram.send(f"✅ {kind} hesap {trader.trader_login} onaylandı: sinyallerde işlem açılacak.")
    return HTMLResponse(f"<h3>✅ {kind} hesap {trader.trader_login} onaylandı. İşlemler başlayacak.</h3>"
                        "<p>Durdurmak için /ctrader/disarm/&lt;token&gt; adresini açın.</p>")


@app.get("/ctrader/disarm/{token}", response_class=HTMLResponse)
async def ctrader_disarm(token: str) -> HTMLResponse:
    _check(token)
    store.set_armed(None)
    await telegram.send("⏸ Canlı hesap onayı kaldırıldı: yeni işlem açılmaz (açık pozisyonlar yerinde kalır).")
    return HTMLResponse("<h3>⏸ Yeni işlemler durduruldu. Açık pozisyonlar yerinde kaldı.</h3>")


# ── cTrader yetkilendirme (telefondan da yapılabilir) ───────────────────────
def _redirect_uri() -> str:
    if not settings.public_url:
        raise HTTPException(status_code=500, detail="PUBLIC_URL tanımlı değil")
    return f"{settings.public_url}/ctrader/callback"


@app.get("/ctrader/login/{token}")
async def ctrader_login(token: str) -> RedirectResponse:
    _check(token)
    if not settings.client_id:
        raise HTTPException(status_code=500, detail="CTRADER_CLIENT_ID tanımlı değil")
    _login["until"] = time.time() + 600
    q = urlencode({"client_id": settings.client_id, "redirect_uri": _redirect_uri(), "scope": "trading"})
    return RedirectResponse(f"{AUTH_URI}?{q}")


@app.get("/ctrader/callback", response_class=HTMLResponse)
async def ctrader_callback(code: str = "", error: str = "") -> HTMLResponse:
    # Yalnızca /ctrader/login ile başlatılan 10 dakikalık pencerede kabul edilir
    if time.time() > _login["until"]:
        raise HTTPException(status_code=404)
    if error or not code:
        return HTMLResponse(f"<h3>Yetki verilmedi: {html.escape(error or 'kod yok')}</h3>", status_code=400)
    params = {"grant_type": "authorization_code", "code": code, "redirect_uri": _redirect_uri(),
              "client_id": settings.client_id, "client_secret": settings.client_secret}
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(TOKEN_URI, params=params)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    access = data.get("accessToken") or data.get("access_token")
    refresh = data.get("refreshToken") or data.get("refresh_token")
    if not access or not refresh:
        log.warning("Token alınamadı: HTTP %s %s", r.status_code, data.get("errorCode") or data.get("description"))
        return HTMLResponse("<h3>Token alınamadı. Uygulama ayarlarındaki Redirect URI'yi kontrol edin.</h3>",
                            status_code=400)
    store.set_tokens(access, refresh)
    _login["until"] = 0.0
    if trader is not None and trader.client is not None:
        await trader.client.close()  # yeni token ile yeniden bağlanır
    await telegram.send("🔑 cTrader yetkisi alındı; hesap bağlanıyor.")
    return HTMLResponse("<h3>✅ cTrader yetkisi kaydedildi. Bu sayfayı kapatabilirsiniz.</h3>")
