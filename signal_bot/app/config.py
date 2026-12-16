"""Ayarlar: tamamı ortam değişkenlerinden okunur (Railway > Variables)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


def _str(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


PLACEHOLDER = "BURAYA_YAPISTIR"


def _secret(name: str) -> str:
    """Kullanıcının dolduracağı yer tutucu değer ("BURAYA_YAPISTIR") boş sayılır."""
    v = _str(name)
    return "" if v.upper().startswith("BURAYA") else v


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "evet", "acik", "açık")


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return float(raw.replace(",", "."))


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


DEFAULT_SYMBOL_MAP = {
    # TradingView sembolü (borsa öneki olmadan) -> cTrader sembol adı
    "BTCUSDT": "BITCOIN",
    "BTCUSDT.P": "BITCOIN",
    "BTCUSD": "BITCOIN",
    "XAUUSD": "XAUUSD",
    "GOLD": "XAUUSD",
}


@dataclass
class Settings:
    webhook_token: str = ""
    telegram_token: str = ""
    telegram_chat_id: str = ""
    # cTrader
    execute: bool = False
    ctrader_env: str = "demo"
    allow_live: bool = False
    client_id: str = ""
    client_secret: str = ""
    access_token: str = ""
    refresh_token: str = ""
    account_id: int | None = None
    public_url: str = ""
    label: str = "IMPERION"
    # Risk
    risk_pct: float = 1.0
    daily_loss_pct: float = 2.0
    max_total_risk_pct: float = 3.0
    max_positions: int = 3
    symbol_map: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_SYMBOL_MAP))
    allowed_tf: set[str] = field(default_factory=set)
    data_dir: str = "/data"
    # TradingView'siz motor (cTrader mumlarıyla sinyal üretir)
    engine: bool = True
    engine_symbols: str = "BITCOIN:crypto,XAUUSD:other,#USNDAQ100:nas"
    exit_model: str = "A"
    engine_window: int = 2000
    session_filter: bool = True

    @property
    def ctrader_host(self) -> str:
        return "live.ctraderapi.com" if self.ctrader_env == "live" else "demo.ctraderapi.com"

    @property
    def ctrader_ready(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def problems(self) -> list[str]:
        """Başlangıçta günlüğe yazılan yapılandırma uyarıları."""
        out: list[str] = []
        if len(self.webhook_token) < 16:
            out.append("WEBHOOK_TOKEN en az 16 karakter olmalı (webhook kabul edilmeyecek).")
        if not (self.telegram_token and self.telegram_chat_id):
            out.append("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID eksik: Telegram mesajı gönderilmez.")
        if self.engine and not self.ctrader_ready:
            out.append("ENGINE açık ama cTrader bağlantısı yok: motor veri alamaz, sinyal üretilmez.")
        if self.execute and not self.ctrader_ready:
            out.append("EXECUTE açık ama CTRADER_CLIENT_ID / CTRADER_CLIENT_SECRET eksik: işlem açılmaz.")
        if self.ctrader_env == "live" and not self.account_id:
            out.append("CTRADER_ENV=live ama CTRADER_ACCOUNT_ID yok: canlı hesap numarası girilmeden işlem açılmaz.")
        if self.ctrader_env == "live" and not self.allow_live:
            out.append("CTRADER_ENV=live ama CTRADER_ALLOW_LIVE açık değil: canlı hesapta işlem açılmaz.")
        return out


def load_settings() -> Settings:
    symbol_map = dict(DEFAULT_SYMBOL_MAP)
    raw_map = _str("SYMBOL_MAP")
    if raw_map:
        symbol_map.update({k.upper(): v for k, v in json.loads(raw_map).items()})
    allowed = {t.strip() for t in _str("ALLOWED_TF").split(",") if t.strip()}
    acc = _str("CTRADER_ACCOUNT_ID")
    data_dir = _str("DATA_DIR", "/data" if os.path.isdir("/data") else "./data")
    env = _str("CTRADER_ENV", "demo").lower()
    return Settings(
        webhook_token=_str("WEBHOOK_TOKEN"),
        telegram_token=_str("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_str("TELEGRAM_CHAT_ID"),
        execute=_bool("EXECUTE", False),
        ctrader_env="live" if env == "live" else "demo",
        allow_live=_bool("CTRADER_ALLOW_LIVE", False),
        client_id=_secret("CTRADER_CLIENT_ID"),
        client_secret=_secret("CTRADER_CLIENT_SECRET"),
        access_token=_str("CTRADER_ACCESS_TOKEN"),
        refresh_token=_str("CTRADER_REFRESH_TOKEN"),
        account_id=int(acc) if acc else None,
        public_url=_str("PUBLIC_URL").rstrip("/"),
        label=_str("ORDER_LABEL", "IMPERION")[:20],
        risk_pct=_float("RISK_PCT", 1.0),
        daily_loss_pct=_float("DAILY_LOSS_PCT", 2.0),
        max_total_risk_pct=_float("MAX_TOTAL_RISK_PCT", 3.0),
        max_positions=_int("MAX_POSITIONS", 3),
        symbol_map=symbol_map,
        allowed_tf=allowed,
        data_dir=data_dir,
        engine=_bool("ENGINE", True),
        engine_symbols=_str("ENGINE_SYMBOLS", "BITCOIN:crypto,XAUUSD:other,#USNDAQ100:nas"),
        exit_model=(_str("EXIT_MODEL", "A")[:1].upper() if _str("EXIT_MODEL", "A")[:1].upper() in "ABCDE" else "A"),
        engine_window=max(300, _int("ENGINE_WINDOW", 2000)),
        session_filter=_bool("SESSION_FILTER", True),
    )
