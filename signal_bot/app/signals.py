"""IMPERION X Pro JSON alarmlarını ayrıştırır.

Pine tarafı (Alarm mesaj biçimi = JSON) şu olayları gönderir:
  entry  -> sinyal mumu kapandı; giriş, SL, TP1/2/3 (3.4: stage=provisional, giriş sonraki açılışta kesinleşir)
  open   -> (3.4) sonraki mumun açılışı: kesin giriş ve seviyeler, aynı kimlik (stage=final)
  tp1/tp2 -> hedef görüldü (sl alanı korumaya alınmış güncel stop; hits: bu mumda görülen hedefler)
  exit   -> plan kapandı (reason: TP3, Stop, Süre doldu, Yön değişti ...; hits: aynı mumda görülen hedefler)
Elle deneme için {"event": "test"} de kabul edilir. 3.3 alarmları (yeni alanlar olmadan) da okunur.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

EVENTS = {"entry", "open", "tp1", "tp2", "exit", "test"}
SOURCES = {"fp", "sub", "clv", "none", ""}


class SignalError(ValueError):
    pass


@dataclass
class Signal:
    event: str
    id: str = ""
    symbol: str = ""  # TradingView tickerid, ör. BINANCE:BTCUSDT
    tf: str = ""
    direction: int = 0  # 1 LONG, -1 SHORT
    model: str = ""
    setup: str = ""
    regime: str = ""
    score: float | None = None
    data: str = ""
    entry: float | None = None
    sl: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    tp3: float | None = None
    remaining: float | None = None
    reason: str = ""
    r_gross: float | None = None
    r_net: float | None = None
    time: int | None = None
    version: str = ""
    native: bool = False  # True: sinyal cTrader verisiyle üretildi (sembol cTrader adı, fiyat farkı yok)
    # 3.4 alanları (3.3 alarmlarında boş kalır)
    stage: str = ""  # provisional | final
    seq: int | None = None
    plan_time: int | None = None  # sinyal mumunun açılış zamanı (ms)
    hits: str = ""  # "tp1,tp2"
    reached: int | None = None
    gap_fill: bool = False
    ambiguous: bool = False
    tags: str = ""
    trend_age: float | None = None
    trend_med: float | None = None
    dvol: float | None = None
    cand_n: int | None = None
    src_bar: str = ""
    src_20: str = ""
    src_prof: str = ""
    delta_bypass: bool = False

    @property
    def ticker(self) -> str:
        """Borsa öneki olmadan sembol: BINANCE:BTCUSDT -> BTCUSDT."""
        return self.symbol.split(":")[-1].upper()

    @property
    def side_name(self) -> str:
        return "LONG" if self.direction == 1 else "SHORT"

    @property
    def model_code(self) -> str:
        m = self.model.strip()[:1].upper()
        return m if m and m in "ABCDE" else "A"

    @property
    def hit_list(self) -> list[str]:
        return [h for h in self.hits.split(",") if h in ("tp1", "tp2", "tp3")]

    @property
    def key(self) -> str:
        # Ayar değişince plan numaraları kayabilir: zaman da anahtara katılır
        return f"{self.id}|{self.event}|{self.time or ''}"


def _num(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _bool(v) -> bool:
    return v is True or str(v).strip().lower() in ("true", "1", "yes")


def _src(v) -> str:
    x = str(v or "").strip().lower()[:6]
    return x if x in SOURCES else ""


def _int(v) -> int | None:
    x = _num(v)
    return int(x) if x is not None else None


def parse_alert(body: bytes | str) -> Signal:
    text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
    text = text.strip()
    if not text:
        raise SignalError("Boş alarm gövdesi")
    # Pine str.tostring(na) -> "NaN"; JSON'da geçersiz olduğu için null yapılır
    text = re.sub(r"(?<=[:\[,])\s*-?NaN\b", "null", text)
    try:
        d = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SignalError(f"JSON okunamadı: {exc.msg}") from exc
    if not isinstance(d, dict):
        raise SignalError("Alarm bir JSON nesnesi olmalı")
    event = str(d.get("event", "")).strip().lower()
    if event not in EVENTS:
        raise SignalError(f"Bilinmeyen olay: {event!r}")
    raw_dir = str(d.get("dir", "")).upper()
    sig = Signal(
        event=event,
        id=str(d.get("id", ""))[:80],
        symbol=str(d.get("symbol", ""))[:40],
        tf=str(d.get("tf", ""))[:10],
        direction=1 if raw_dir == "LONG" else -1 if raw_dir == "SHORT" else 0,
        model=str(d.get("model", ""))[:40],
        setup=str(d.get("setup", ""))[:60],
        regime=str(d.get("regime", ""))[:40],
        score=_num(d.get("score")),
        data=str(d.get("data", ""))[:4],
        entry=_num(d.get("entry")),
        sl=_num(d.get("sl")),
        tp1=_num(d.get("tp1")),
        tp2=_num(d.get("tp2")),
        tp3=_num(d.get("tp3")),
        remaining=_num(d.get("remaining")),
        reason=str(d.get("reason", ""))[:60],
        r_gross=_num(d.get("r_gross")),
        r_net=_num(d.get("r_net")),
        time=int(_num(d.get("time")) or 0) or None,
        version=str(d.get("v", ""))[:8],
        stage=str(d.get("stage", ""))[:12],
        seq=_int(d.get("seq")),
        plan_time=_int(d.get("plan_time")),
        hits=",".join(h for h in str(d.get("hits", "")).lower().split(",") if h in ("tp1", "tp2", "tp3")),
        reached=_int(d.get("reached")),
        gap_fill=_bool(d.get("gap_fill")),
        ambiguous=_bool(d.get("ambiguous")),
        tags=",".join(t for t in str(d.get("tags", "")).lower().split(",") if t in ("wick", "retest", "double", "fvg_touch")),
        trend_age=_num(d.get("trend_age")),
        trend_med=_num(d.get("trend_med")),
        dvol=_num(d.get("dvol")),
        cand_n=_int(d.get("cand_n")),
        src_bar=_src(d.get("src_bar")),
        src_20=_src(d.get("src_20")),
        src_prof=_src(d.get("src_prof")),
        delta_bypass=_bool(d.get("delta_bypass")),
    )
    if event == "test":
        return sig
    if not sig.id or not sig.symbol or sig.direction == 0:
        raise SignalError("id, symbol ve dir alanları gerekli")
    if event in ("entry", "open"):
        if None in (sig.entry, sig.sl, sig.tp3):
            raise SignalError("entry olayı için entry, sl ve tp3 gerekli")
        risk = sig.direction * (sig.entry - sig.sl)
        reward = sig.direction * (sig.tp3 - sig.entry)
        if risk <= 0 or reward <= 0:
            raise SignalError("SL / TP girişin yanlış tarafında")
    return sig
