"""IMPERION X Pro 3.4 sinyal motorunun Python karşılığı (TradingView'siz).

Kaynak: pine/IMPERION_X_Pro34.pine (sinyal mantığı 3.3 ile aynı), varsayılan ayarlar (Day trade, Sabit ATR stopu, Klasik skor,
gelişmiş filtreler ve sinyal laboratuvarı kapalı). Yalnız sinyal ve plan hesaplanır; çizim yoktur.

Veri: grafik periyodu mumları (1 saatlik), mum içi delta için alt periyot mumları (5 dakika) ve
üst periyot oyları için 4 saatlik / günlük / haftalık mumlar. Hepsi aynı kaynaktan (cTrader) gelir.
Her çağrıda pencere baştan hesaplanır; sonuç yalnız verilere bağlıdır (yeniden başlatmada aynı kalır).

3.4 eklemeleri (varsayılanlarda sinyali değiştirmez): veri yoksa politikası, delta kaynak kodları, aynı mumdaki
olayların tek kayıtta birleşmesi (hits), boşlukta stop / belirsiz mum işaretleri, son adayın elenme nedeni, fitil reddi /
kırıp test etme / çifte olay etiketleri, FVG takip listesi, trend yaşı, yönlü oynaklık ve E çıkış modeli.
"""
from __future__ import annotations

import bisect
import math
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import ta
from .ta import nz, pine_round, round_tick

SWING = 5
MOMLEN = 14
SMOOTH = 5
EXTREME = 45
CVDLEN = 20
FLATLEN = 14
SMCLEN = 8
OBLIFE = 300
SETUP = 5
MINEFF = 0.12

SRC_NAMES = ["Kırılım (BOS)", "Yapı değişimi (CHoCH)", "Güçlü yapı değişimi (MSS)", "Likidite süpürmesi",
             "Order block teması", "Sıkışmadan çıkış", "Bant testi", "OTE geri çekilme", "FVG ilk dönüş"]
MODEL_NAMES = {"A": "A • Tam (v2.7)", "B": "B • Başabaş", "C": "C • Dengeli 33/33/34", "D": "D • Takip 25/25/50",
               "E": "E • Uç takip 25/25/50"}
MODEL_FRAC = {"A": (0.0, 0.0), "B": (0.0, 0.0), "C": (0.33, 0.33), "D": (0.25, 0.25), "E": (0.25, 0.25)}
MODELS = "ABCDE"
# Pine "Normalize (10 bileşen)" skor ağırlıkları (Python motoru Klasik skoru kullanır; tam veride payda 100 olmalı)
NORMALIZE_WEIGHTS = {"rejim": 15, "adaptif trend": 15, "üst periyot": 15, "yapı ve likidite": 15, "delta": 15,
                     "dönem VWAP": 5, "önceki POC": 5, "momentum": 5, "hacim anomalisi": 5, "hedef uygunluğu": 5}

LDN, NY, TOKYO = ZoneInfo("Europe/London"), ZoneInfo("America/New_York"), ZoneInfo("Asia/Tokyo")


@dataclass
class Bar:
    t: int  # açılış zamanı, epoch saniye (UTC)
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass
class Params:
    trend_len: int = 24  # Day trade → "Kısa"
    width: float = 1.1
    macro_len: int = 72
    confirm_bars: int = 3
    min_score: int = 55
    strong_min: int = 70
    gap: int = 2
    need_delta: bool = True
    comp_k: float = 2.5
    comp_eff: float = 0.25
    stop_k: float = 1.6
    max_stop_k: float = 3.0
    move_be: bool = False
    plan_bars: int = 100
    entry_next: bool = True
    exit_model: str = "A"
    trail_k: float = 2.0
    session: bool = True
    mtf_mode: str = "Çoğunluk"  # Day trade
    # 3.4
    no_data: str = "pass"  # veri yoksa: "pass" (Geç, 3.3) | "block" (Engelle)
    no_weak_data: bool = False  # C / D veri sınıfında giriş yapma (veri kalitesi engeli)
    retest_life: int = 30
    age_n: int = 30
    dv_len: int = 24
    fvg_max: int = 5


@dataclass
class Event:
    kind: str  # entry | tp1 | tp2 | exit
    i: int  # mum sırası
    t: int  # mum açılış zamanı (s)
    t_close: int  # mum kapanış zamanı (ms)
    dir: int
    plan_t: int  # planın sinyal mumunun açılış zamanı (kimlik)
    entry: float
    sl: float
    tp1: float
    tp2: float
    tp3: float
    score: int
    setup: str
    regime: str
    data: str
    remaining: float
    reason: str = ""
    r_gross: float | None = None
    # 3.4 kayıt alanları
    hits: str = ""  # bu mumda görülen hedefler: "tp1,tp2"
    reached: int = 0
    gap_fill: bool = False  # stop, fiyat boşluğunda açılıştan gerçekleşti
    ambiguous: bool = False  # aynı mumda stop ve sonraki hedef görüldü (stop sayıldı)
    tags: str = ""  # wick, retest, double, fvg_touch
    trend_age: int | None = None
    trend_med: float | None = None
    dvol: float | None = None
    cand_n: int = 0
    src_bar: str = ""  # fp | sub | clv | none
    src_20: str = ""
    delta_bypass: bool = False
    stage: str = ""  # entry: provisional (giriş sonraki açılışta) | final


@dataclass
class Result:
    events: list[Event] = field(default_factory=list)
    last: dict = field(default_factory=dict)  # son mumun pano değerleri (durum mesajı için)
    stats: dict = field(default_factory=dict)  # 3.4 sayaçları (elenen aday, FVG, veri yoksa geçişi ...)
    series: dict = field(default_factory=dict)  # araştırma için: atr, phase_changed (aynı girişlerde model karşılaştırması)


class Plan:
    """Tek çıkış modeliyle plan (Pine plan motoru): SL önce kontrol edilir, boşlukta stop açılıştan gerçekleşir,
    stop taşıma TP'nin görüldüğü mumun kapanışında yapılır. E modeli: girişten beri uç fiyat − takip mesafesi."""

    def __init__(self, d: int, start: int, ref: float, unit: float, tick: float, model: str, p: Params):
        self.d, self.start, self.tick, self.model, self.p = d, start, tick, model, p
        self.unit = unit
        self.f1, self.f2 = MODEL_FRAC.get(model, (0.0, 0.0))
        self.idx = MODELS.index(model) if model in MODELS else 0
        self.rem, self.real, self.reach, self.open = 1.0, 0.0, 0, True
        self.ext_hi = self.ext_lo = None
        self.set_ref(ref)

    def set_ref(self, ref: float) -> None:
        t, d, u = self.tick, self.d, self.unit
        self.ref = round_tick(ref, t)
        self.stop = round_tick(self.ref - d * u, t)
        self.tp1 = round_tick(self.ref + d * u, t)
        self.tp2 = round_tick(self.ref + d * u * 2, t)
        self.tp3 = round_tick(self.ref + d * u * 3, t)

    def step(self, i: int, o: float, h: float, l: float, c: float, a: float | None, phase_changed: bool) -> dict | None:
        """Kapanmış bir mumu işler. Dönüş: None, {"kind": "tp1"/"tp2", ...} ya da {"kind": "exit", ...}."""
        if not self.open or i <= self.start:
            return None
        d, p = self.d, self.p
        far_p = h if d == 1 else l
        adv_p = l if d == 1 else h
        self.ext_hi = h if self.ext_hi is None else max(self.ext_hi, h)
        self.ext_lo = l if self.ext_lo is None else min(self.ext_lo, l)
        time_up = i - self.start >= p.plan_bars
        g_exit = time_up or phase_changed
        g_why = "Süre doldu" if time_up else "Yön değişti"
        px = None
        why = ""
        hit1 = hit2 = hit3 = False
        gap = amb = False
        if d * (adv_p - self.stop) <= 0:
            next_t = self.tp1 if self.reach == 0 else self.tp2 if self.reach == 1 else self.tp3
            amb = d * (far_p - next_t) >= 0
            gap = d * (o - self.stop) < 0
            px = o if gap else self.stop
            r = self.reach
            why = "Stop oldu" if r == 0 else (f"TP{r} sonrası başabaş" if self.stop == self.ref else
                                              f"TP{r} sonrası takip stopu" if d * (self.stop - self.ref) > 0 else
                                              f"TP{r} sonra stop")
        else:
            hit1 = self.reach < 1 and d * (far_p - self.tp1) >= 0
            hit2 = self.reach < 2 and d * (far_p - self.tp2) >= 0
            hit3 = self.reach < 3 and d * (far_p - self.tp3) >= 0
            if hit1:
                self.real += self.f1
                self.rem -= self.f1
                self.reach = 1
            if hit2:
                self.real += 2.0 * self.f2
                self.rem -= self.f2
                self.reach = 2
            if hit3:
                self.reach = 3
                px, why = self.tp3, "TP3 tamamlandı"
            elif g_exit:
                px, why = c, g_why + (f" (TP{self.reach} sonrası)" if self.reach > 0 else "")
            elif self.reach >= 1 and (self.idx != 0 or p.move_be):
                ns = max(self.stop, self.ref) if d == 1 else min(self.stop, self.ref)
                if self.idx in (3, 4) and a is not None:
                    base = c if self.idx == 3 else (self.ext_hi if d == 1 else self.ext_lo)
                    cand_s = round_tick(base - d * p.trail_k * a, self.tick)
                    floor_s = self.tp1 if self.reach >= 2 else self.ref
                    ns = max(ns, cand_s, floor_s) if d == 1 else min(ns, cand_s, floor_s)
                if d * (c - ns) <= 0:
                    px = c
                    why = f"Koruma kapanışı ({'uç takip, ' if self.idx == 4 else ''}TP{self.reach} sonrası)"
                else:
                    self.stop = ns
        hits = ",".join(k for k, v in (("tp1", hit1), ("tp2", hit2), ("tp3", hit3)) if v)
        if px is not None:
            r_g = self.real + self.rem * d * (px - self.ref) / self.unit
            self.open = False
            return {"kind": "exit", "px": px, "reason": why, "r_gross": round(r_g, 3), "hits": hits,
                    "reached": self.reach, "gap_fill": gap, "ambiguous": amb, "remaining": 0.0}
        if hit1 or hit2:
            return {"kind": "tp2" if hit2 else "tp1", "reason": "target", "r_gross": round(self.real, 3), "hits": hits,
                    "reached": self.reach, "gap_fill": False, "ambiguous": False, "remaining": round(self.rem, 2)}
        return None


def _in_sess(t: int, tz: ZoneInfo, h0: int, h1: int) -> bool:
    lt = datetime.fromtimestamp(t, tz)
    return h0 <= lt.hour < h1


def session_ok(t: int, asset: str) -> bool:
    """Otomatik seans (Day trade): Nasdaq NY 09-16, kripto 07-17 UTC, diğerleri Londra 07-12 veya NY 08-17."""
    if asset == "nas":
        return _in_sess(t, NY, 9, 16)
    if asset == "crypto":
        h = datetime.fromtimestamp(t, timezone.utc).hour
        return 7 <= h < 17
    return _in_sess(t, LDN, 7, 12) or _in_sess(t, NY, 8, 17)


def trend_series(bars: list[Bar], n: int, k: float):
    """f_trend: uyarlamalı orta çizgi, bant ve yön (yön kalıcıdır)."""
    hlc3 = [(b.h + b.l + b.c) / 3.0 for b in bars]
    absd = [None] + [abs(hlc3[i] - hlc3[i - 1]) for i in range(1, len(bars))]
    travel = ta.msum(absd, n)
    a14 = ta.atr([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], 14)
    a = 2.0 / (n + 1.0)
    mid, pad, side, eff = [], [], [], []
    m = None
    s = 0
    for i, b in enumerate(bars):
        tr = travel[i]
        e = min(1.0, abs(hlc3[i] - hlc3[i - n]) / tr) if tr is not None and tr > 0 and i >= n else 0.0
        gain = a + (0.46 - a) * e * e
        m = hlc3[i] if m is None else m + gain * (hlc3[i] - m)
        p = a14[i] * k * (1.15 - 0.45 * e) if a14[i] is not None else None
        if p is not None:
            if b.c > m + p:
                s = 1
            elif b.c < m - p:
                s = -1
        mid.append(m)
        pad.append(p)
        side.append(s)
        eff.append(e)
    return mid, pad, side, eff


def htf_votes(bars: list[Bar], htf: list[Bar], p: Params) -> list[int | None]:
    """Her grafik mumu için üst periyodun KAPANMIŞ son mumundaki trend yönü (lookahead_on + side[1])."""
    if len(htf) < 2:
        return [None] * len(bars)
    _, _, side, _ = trend_series(htf, p.trend_len, p.width)
    starts = [b.t for b in htf]
    out: list[int | None] = []
    for b in bars:
        k = bisect.bisect_right(starts, b.t) - 1  # grafik mumunu içeren üst periyot mumu
        out.append(side[k - 1] if k >= 1 else None)
    return out


def intrabar(bars: list[Bar], sub: list[Bar], tf_sec: int):
    """Mum içi işaretli hacim (alt periyot mumunun yönü × hacmi) ve toplam hacim, grafik mumu başına."""
    net = [0.0] * len(bars)
    vol = [0.0] * len(bars)
    cnt = [0] * len(bars)
    idx = {b.t: i for i, b in enumerate(bars)}
    prev_c = None
    for s in sub:
        start = s.t - (s.t % tf_sec)
        d = 1.0 if s.c > s.o else -1.0 if s.c < s.o else (math.copysign(1.0, s.c - prev_c) if prev_c is not None and s.c != prev_c else 0.0)
        prev_c = s.c
        i = idx.get(start)
        if i is None:
            continue
        net[i] += d * s.v
        vol[i] += s.v
        cnt[i] += 1
    return net, vol, cnt


def run(bars: list[Bar], sub: list[Bar], htfs: list[list[Bar]], tick: float, asset: str,
        p: Params | None = None, tf_sec: int = 3600, sub_sec: int = 300) -> Result:
    p = p or Params()
    n = len(bars)
    res = Result()
    if n < 60:
        return res
    o = [b.o for b in bars]
    h = [b.h for b in bars]
    l = [b.l for b in bars]
    c = [b.c for b in bars]
    v = [max(0.0, b.v) for b in bars]

    atr = ta.atr(h, l, c, 14)
    mean_v = ta.shift(ta.sma(v, 20))
    rel_v = [v[i] / mean_v[i] if mean_v[i] else 0.0 for i in range(n)]
    mid, pad, trend, efficiency = trend_series(bars, p.trend_len, p.width)
    _, _, macro_side, _ = trend_series(bars, p.macro_len, 1.6)
    ceiling = [mid[i] + pad[i] if pad[i] is not None else None for i in range(n)]
    floor_b = [mid[i] - pad[i] if pad[i] is not None else None for i in range(n)]

    votes = [htf_votes(bars, hb, p) for hb in htfs]
    voters = sum(1 for hb in htfs if len(hb) >= 2)

    # Delta: mum içi veri (alt periyot) → yoksa CLV tahmini
    sub_net, sub_vol, sub_cnt = intrabar(bars, sub, tf_sec)
    clv = [max(-1.0, min(1.0, (2 * c[i] - h[i] - l[i]) / (h[i] - l[i]))) if h[i] > l[i] else 0.0 for i in range(n)]
    proxy_sum = ta.msum([v[i] * clv[i] for i in range(n)], CVDLEN)
    proxy_tot = ta.msum(v, CVDLEN)
    micro_sum = ta.msum(sub_net, CVDLEN)
    micro_tot = ta.msum(sub_vol, CVDLEN)
    complete = ta.msum([1.0 if x > 0 else 0.0 for x in sub_vol], CVDLEN)
    exp_sub = max(1, math.ceil(tf_sec / sub_sec))
    good_sub = [1.0 if sub_cnt[i] > 0 and sub_cnt[i] / exp_sub >= 0.9 and v[i] > 0 and abs(sub_vol[i] / v[i] - 1) <= 0.1 else 0.0
                for i in range(n)]
    good_sub_n = ta.msum(good_sub, CVDLEN)

    # Momentum dalgası
    chg = [None] + [abs(c[i] - c[i - 1]) for i in range(1, n)]
    travel_mom = ta.msum(chg, MOMLEN)
    rsi = ta.rsi(c, MOMLEN)
    wave: list[float] = []
    signed_eff: list[float] = []
    for i in range(n):
        tm = travel_mom[i]
        se = (c[i] - c[i - MOMLEN]) / tm if tm is not None and tm > 0 else 0.0
        centered = 2.0 * nz(rsi[i], 50.0) - 100.0 if tm is not None and tm > 0 else 0.0
        raw = 0.55 * centered + 45.0 * se
        adapt = 0.21 + 0.57 * abs(se)
        if i == 0 or tm == 0:
            wave.append(raw)
        else:
            wave.append(wave[-1] + adapt * (raw - wave[-1]))
        signed_eff.append(se)
    sig_line = ta.ema(wave, SMOOTH)

    ph = ta.pivots(h, SWING, SWING, True)
    pl = ta.pivots(l, SWING, SWING, False)
    sph = ta.pivots(h, SMCLEN, SMCLEN, True)
    spl = ta.pivots(l, SMCLEN, SMCLEN, False)
    recent_top = ta.shift(ta.highest(h, FLATLEN))
    recent_bot = ta.shift(ta.lowest(l, FLATLEN))
    flat_path = ta.msum(chg, FLATLEN)
    flat_eff = [abs(c[i] - c[i - FLATLEN]) / flat_path[i] if flat_path[i] else 0.0 for i in range(n)]
    atr_base = ta.sma(atr, 100)
    atr_rank = ta.percentrank(atr, 200)
    # Yönlü oynaklık (3.4): işaretli log getiri kareleri / getiri kareleri, son dv_len mum
    lr = [0.0] + [math.log(c[i] / c[i - 1]) if c[i] > 0 and c[i - 1] > 0 else 0.0 for i in range(1, n)]
    dv_den = ta.msum([x * x for x in lr], p.dv_len)
    dv_num = ta.msum([math.copysign(x * x, x) if x != 0 else 0.0 for x in lr], p.dv_len)
    dir_vol = [dv_num[i] / dv_den[i] if dv_den[i] else None for i in range(n)]

    # ── Durum değişkenleri ──
    phase = pending = streak = epoch = 0
    last_hi = last_lo = None
    hi_bar = lo_bar = None
    high_live = low_live = high_swept = low_swept = False
    leg_top = leg_bot = None
    leg_side = 0
    range_hi = range_lo = None
    range_start = None
    range_wait = 0
    ob: list[list] = []  # [side, top, bot, born, state]
    s_hi = s_lo = None
    s_hi_bar = s_lo_bar = None
    s_hi_open = s_lo_open = False
    structure = 0
    raw_heat_prev = None
    last_zone_up = last_zone_dn = None
    arm_src = sig_src = -1
    armed = 0
    armed_bar = None
    signal_epoch = -1
    last_signal_bar = None
    # Plan
    plan_side = plan_dir = 0
    plan_t = 0
    plan_score = 0
    plan_src = -1
    plan_reg = 4
    plan: Plan | None = None
    block = p.no_data == "block"
    # 3.4 durumları
    phase_bar = None
    age_hist: dict[int, list[int]] = {1: [], -1: []}
    brk_hi = brk_lo = None  # [seviye, mum]
    last_wick = {1: None, -1: None}
    last_ret = {1: None, -1: None}
    last_dbl = None
    fv_touch = {1: None, -1: None}
    gap1 = None  # tek boşluk kuralı (Pine gapDir / gapTop / gapBot / gapBorn): [dir, top, bot, born]
    fvl: list[dict] = []
    cand_first = None
    cand_n = 0
    last_rej = None
    sig_cand_n = 0
    meta: dict = {}
    st = {"blk": {k: 0 for k in ("seans", "trend", "momentum", "delta", "üst-periyot", "risk/hedef", "skor", "veri")},
          "bypass_delta": 0, "fv_overwrite": 0, "fv_full_same": 0, "fv_touch_n": 0, "fv_touch_bars": 0,
          "fv_win": 0, "fv_loss": 0, "ambiguous": 0, "gap_fill": 0}
    res.stats = st
    ser_pc: list[bool] = []
    res.series = {"atr": atr, "phase_changed": ser_pc}

    def reg_name(r: int, d: int) -> str:
        if r == 1:
            return "Güçlü yükseliş" if d == 1 else "Güçlü düşüş" if d == -1 else "Güçlü trend"
        return {2: "Sıkışma", 3: "Genişleme", 0: "Yatay"}.get(r, "Geçiş")

    for i in range(n):
        a = atr[i]
        t_close = (bars[i].t + tf_sec) * 1000
        # Yön (faz): ardışık kapanış onayı
        phase_changed = False
        cand = 1 if trend[i] == 1 and c[i] > mid[i] else -1 if trend[i] == -1 and c[i] < mid[i] else 0
        if cand == 0 or cand == phase:
            pending = streak = 0
        else:
            streak = streak + 1 if cand == pending else 1
            pending = cand
            if streak >= p.confirm_bars:
                if phase != 0 and phase_bar is not None:
                    hist = age_hist[phase]
                    hist.append(i - phase_bar)
                    if len(hist) > p.age_n:
                        hist.pop(0)
                phase_bar = i
                phase = cand
                epoch += 1
                phase_changed = True
                pending = streak = 0

        ser_pc.append(phase_changed)
        test_up = test_dn = False
        if i >= 1 and ceiling[i] is not None and ceiling[i - 1] is not None:
            test_up = (trend[i] == 1 and trend[i - 1] == 1 and c[i - 1] > ceiling[i - 1] and floor_b[i] <= l[i] <= ceiling[i]
                       and c[i] > mid[i] and c[i] > o[i])
            test_dn = (trend[i] == -1 and trend[i - 1] == -1 and c[i - 1] < floor_b[i - 1] and floor_b[i] <= h[i] <= ceiling[i]
                       and c[i] < mid[i] and c[i] < o[i])

        # Üst periyot oyları (Çoğunluk)
        vs = [vt[i] for vt in votes]
        up_n = sum(1 for x in vs if x == 1)
        dn_n = sum(1 for x in vs if x == -1)
        required = voters if p.mtf_mode == "Oy birliği" else voters // 2 + 1
        htf_up = voters == 0 or up_n >= required
        htf_dn = voters == 0 or dn_n >= required

        # Delta
        sub_full = complete[i] == CVDLEN and (micro_tot[i] or 0) > 0
        use_sub = sub_full
        vol_ok = use_sub or (v[i] > 0 and (proxy_tot[i] or 0) > 0)
        cvd = micro_sum[i] if use_sub else proxy_sum[i] if vol_ok else None
        tot = micro_tot[i] if use_sub else proxy_tot[i]
        delta_pct = max(-100.0, min(100.0, 100.0 * cvd / tot)) if vol_ok and cvd is not None and tot else None
        d_class = "B" if use_sub and good_sub_n[i] == CVDLEN else "C" if use_sub or sub_cnt[i] > 0 else "D" if vol_ok else "Yok"
        src_bar = "sub" if sub_vol[i] > 0 else "clv" if v[i] > 0 else "none"
        src_20 = "sub" if use_sub else "clv" if vol_ok else "none"

        # Fiyat yapısı
        break_up = high_live and c[i] > last_hi
        break_dn = low_live and c[i] < last_lo
        sweep_up = low_live and not low_swept and l[i] < last_lo and c[i] > last_lo
        sweep_dn = high_live and not high_swept and h[i] > last_hi and c[i] < last_hi
        # Etiketler (3.4): fitil reddi = süpürme; kırıp test etme; çifte olay
        ret_up = brk_hi is not None and i > brk_hi[1] and i - brk_hi[1] <= p.retest_life and l[i] <= brk_hi[0] < c[i]
        ret_dn = brk_lo is not None and i > brk_lo[1] and i - brk_lo[1] <= p.retest_life and h[i] >= brk_lo[0] > c[i]
        if brk_hi is not None and (ret_up or c[i] < brk_hi[0] or i - brk_hi[1] >= p.retest_life):
            brk_hi = None
        if brk_lo is not None and (ret_dn or c[i] > brk_lo[0] or i - brk_lo[1] >= p.retest_life):
            brk_lo = None
        if break_up:
            brk_hi = [last_hi, i]
        if break_dn:
            brk_lo = [last_lo, i]
        if last_hi is not None and last_lo is not None and h[i] > last_hi and l[i] < last_lo:
            last_dbl = i
        if sweep_up:
            last_wick[1] = i
        if sweep_dn:
            last_wick[-1] = i
        if ret_up:
            last_ret[1] = i
        if ret_dn:
            last_ret[-1] = i
        if break_up:
            high_live = False
        if break_dn:
            low_live = False
        if sweep_up:
            low_swept = True
        if sweep_dn:
            high_swept = True
        if ph[i] is not None:
            if lo_bar is not None and (hi_bar is None or lo_bar > hi_bar) and ph[i] > last_lo:
                leg_top, leg_bot, leg_side = ph[i], last_lo, 1
            last_hi, hi_bar, high_live, high_swept = ph[i], i - SWING, True, False
        if pl[i] is not None:
            if hi_bar is not None and (lo_bar is None or hi_bar > lo_bar) and last_hi > pl[i]:
                leg_top, leg_bot, leg_side = last_hi, pl[i], -1
            last_lo, lo_bar, low_live, low_swept = pl[i], i - SWING, True, False
        if leg_side != 0 and (c[i] > leg_top or c[i] < leg_bot):
            leg_side = 0
        ote_up = ote_dn = False
        if leg_side != 0 and a is not None:
            leg = leg_top - leg_bot
            if leg_side == trend[i] and leg >= a:
                ote_top = leg_top - 0.618 * leg if leg_side == 1 else leg_bot + 0.786 * leg
                ote_bot = leg_top - 0.786 * leg if leg_side == 1 else leg_bot + 0.618 * leg
                ote_up = leg_side == 1 and l[i] <= ote_top and l[i] > leg_bot and c[i] > ote_top and c[i] > o[i]
                ote_dn = leg_side == -1 and h[i] >= ote_bot and h[i] < leg_top and c[i] < ote_bot and c[i] < o[i]

        compressed = False
        if recent_top[i] is not None and i >= 1 and atr[i - 1] is not None:
            rng = recent_top[i] - recent_bot[i]
            compressed = rng > tick * 3 and rng <= atr[i - 1] * p.comp_k and flat_eff[i - 1] < p.comp_eff
        if range_start is None and compressed and i >= range_wait:
            range_hi, range_lo, range_start = recent_top[i], recent_bot[i], i
        release_up = range_start is not None and c[i] > range_hi
        release_dn = range_start is not None and c[i] < range_lo
        if range_start is not None and (release_up or release_dn or i - range_start >= FLATLEN * 3):
            range_start = None
            range_wait = i + FLATLEN

        # Order block'lar
        ob_up = ob_dn = False
        for k in range(len(ob) - 1, -1, -1):
            z = ob[k]
            kill = i - z[3] > OBLIFE
            if not kill:
                through = c[i] < z[2] if z[0] == 1 else c[i] > z[1]
                if through:
                    if z[4] == 0:
                        z[4], z[0], z[3] = 1, -z[0], i
                    else:
                        kill = True
                elif z[0] == 1 and l[i] <= z[1] and c[i] > z[1]:
                    ob_up = True
                elif z[0] == -1 and h[i] >= z[2] and c[i] < z[2]:
                    ob_dn = True
            if kill:
                ob.pop(k)
        if s_hi_open and c[i] > s_hi:
            s_hi_open = False
            m = min(i - s_hi_bar, 200)
            pick, mn = 1, l[i - 1]
            for j in range(1, m + 1):
                if l[i - j] < mn:
                    mn, pick = l[i - j], j
            ob.append([1, h[i - pick], l[i - pick], i - pick, 0])
            if len(ob) > 20:
                ob.pop(0)
        if s_lo_open and c[i] < s_lo:
            s_lo_open = False
            m = min(i - s_lo_bar, 200)
            pick, mx = 1, h[i - 1]
            for j in range(1, m + 1):
                if h[i - j] > mx:
                    mx, pick = h[i - j], j
            ob.append([-1, h[i - pick], l[i - pick], i - pick, 0])
            if len(ob) > 20:
                ob.pop(0)
        if sph[i] is not None:
            s_hi, s_hi_bar, s_hi_open = sph[i], i - SMCLEN, True
        if spl[i] is not None:
            s_lo, s_lo_bar, s_lo_open = spl[i], i - SMCLEN, True

        # FVG (3.4, yalnız ölçüm): tek boşluk kuralının sayaçları ve en çok fvg_max aktif boşluk takibi
        if a is not None and a > 0 and i >= 2:
            new_gap = l[i] > h[i - 2] + 0.15 * a or h[i] < l[i - 2] - 0.15 * a
            if gap1 is not None:
                gd, gt, gb, gborn = gap1
                g_long = gd == 1 and l[i] <= gt < c[i] and i - gborn <= 100
                g_short = gd == -1 and h[i] >= gb > c[i] and i - gborn <= 100
                if (g_long and l[i] <= gb) or (g_short and h[i] >= gt):
                    st["fv_full_same"] += 1
                if g_long or g_short or i - gborn > 100 or (gd == 1 and l[i] <= gb) or (gd == -1 and h[i] >= gt):
                    gap1 = None
            for g in list(reversed(fvl)):
                if g["touch"] is not None and g["out"] == 0 and i > g["touch"]:
                    adv = l[i] <= g["ref"] - g["u"] if g["dir"] == 1 else h[i] >= g["ref"] + g["u"]
                    fav = h[i] >= g["ref"] + g["u"] if g["dir"] == 1 else l[i] <= g["ref"] - g["u"]
                    if adv:
                        g["out"] = -1
                        st["fv_loss"] += 1
                    elif fav:
                        g["out"] = 1
                        st["fv_win"] += 1
                if g["alive"]:
                    span = max(tick, g["top"] - g["bot"])
                    g["fill"] = max(g["fill"], min(1.0, (g["top"] - l[i] if g["dir"] == 1 else h[i] - g["bot"]) / span))
                    touched = l[i] <= g["top"] if g["dir"] == 1 else h[i] >= g["bot"]
                    if touched and g["touch"] is None:
                        g["touch"], g["ref"], g["u"] = i, c[i], p.stop_k * a
                        st["fv_touch_n"] += 1
                        st["fv_touch_bars"] += i - g["born"]
                        fv_touch[g["dir"]] = i
                    full = l[i] <= g["bot"] if g["dir"] == 1 else h[i] >= g["top"]
                    ret = (l[i] <= g["top"] < c[i]) if g["dir"] == 1 else (h[i] >= g["bot"] > c[i])
                    if full or ret or i - g["born"] > 100:
                        g["alive"] = False
                        g["why"] = "dolum" if full else "dönüş" if ret else "süre"
                if not g["alive"] and (g["touch"] is None or g["out"] != 0 or i - g["touch"] > 200):
                    fvl.remove(g)
            if new_gap:
                gd = 1 if l[i] > h[i - 2] else -1
                if gap1 is not None:
                    st["fv_overwrite"] += 1
                top, bot = (l[i], h[i - 2]) if gd == 1 else (l[i - 2], h[i])
                gap1 = [gd, top, bot, i]
                fvl.append({"dir": gd, "born": i, "top": top, "bot": bot, "fill": 0.0, "touch": None, "ref": None,
                            "u": None, "out": 0, "alive": True, "why": ""})
                if sum(1 for g in fvl if g["alive"]) > p.fvg_max:
                    for g in fvl:
                        if g["alive"]:
                            g["alive"], g["why"] = False, "taşma"
                            break

        spread_bar = max(tick, h[i] - l[i])
        displacement = a is not None and abs(c[i] - o[i]) >= 0.8 * a and abs(c[i] - o[i]) >= 0.65 * spread_bar
        choch_up = break_up and structure == -1
        choch_dn = break_dn and structure == 1
        if break_up or break_dn:
            structure = 1 if break_up else -1

        # Rejim
        atr_ratio = a / atr_base[i] if a is not None and atr_base[i] else 1.0
        if compressed or (nz(atr_rank[i], 50.0) < 20 and efficiency[i] < 0.2):
            regime = 2
        elif atr_ratio > 1.3 and rel_v[i] > 1.2:
            regime = 3
        elif trend[i] != 0 and efficiency[i] >= 0.3 and i >= 1 and math.copysign(1, mid[i] - mid[i - 1]) == trend[i] and mid[i] != mid[i - 1]:
            regime = 1
        elif efficiency[i] < MINEFF:
            regime = 0
        else:
            regime = 4

        # Isı ve skor
        norm_atr = max(nz(a, h[i] - l[i]), tick)

        def unit_c(x: float) -> float:
            return max(0.0, min(1.0, x))

        raw_heat = (29.0 * unit_c(phase * (c[i] - mid[i]) / (1.9 * norm_atr))
                    + 25.0 * unit_c(phase * (c[i] - c[i - 3]) / (1.7 * norm_atr) if i >= 3 else 0.0)
                    + 18.0 * unit_c(phase * signed_eff[i] / 0.66)
                    + 16.0 * unit_c(phase * wave[i] / 63.0)
                    + 12.0 * unit_c(phase * (c[i] - o[i]) / (0.82 * norm_atr)))
        heat = 0.0 if phase == 0 else raw_heat if phase_changed else 0.8 * raw_heat + 0.2 * nz(raw_heat_prev, raw_heat)
        raw_heat_prev = raw_heat
        if ob_up or ote_up or sweep_up or release_up:
            last_zone_up = i
        if ob_dn or ote_dn or sweep_dn or release_dn:
            last_zone_dn = i

        def score(d: int) -> int:
            s = 0.25 * heat
            s += 20.0 * (up_n if d == 1 else dn_n) / voters if voters > 0 else 10.0
            s += 20.0 if macro_side[i] == d else 10.0 if macro_side[i] == 0 else 0.0
            if vol_ok and d * nz(delta_pct) > 0:
                s += 15.0 * min(1.0, abs(nz(delta_pct)) / 30.0)
            s += 10.0 * min(1.0, rel_v[i] / 1.5)
            lz = last_zone_up if d == 1 else last_zone_dn
            s += 10.0 if lz is not None and i - lz <= SETUP else 0.0
            return pine_round(min(100.0, s))

        sc_up, sc_dn = score(1), score(-1)

        # Seçici sinyal
        event_up = break_up or sweep_up or ob_up or release_up or test_up or ote_up
        event_dn = break_dn or sweep_dn or ob_dn or release_dn or test_dn or ote_dn

        def src(d: int) -> int:
            if d == 1:
                return (2 if displacement else 1) if break_up and choch_up else 0 if break_up else 3 if sweep_up else 4 if ob_up \
                    else 5 if release_up else 6 if test_up else 7 if ote_up else 8
            return (2 if displacement else 1) if break_dn and choch_dn else 0 if break_dn else 3 if sweep_dn else 4 if ob_dn \
                else 5 if release_dn else 6 if test_dn else 7 if ote_dn else 8

        ready = i >= max(50, p.trend_len + SMOOTH) and a is not None and a > 0
        locked = plan_side != 0
        gap_ok = last_signal_bar is None or i - last_signal_bar >= p.gap
        if phase_changed or locked or (armed != 0 and i - armed_bar > SETUP):
            armed = 0
        if not locked and phase != 0 and (event_up or event_dn):
            req = 0 if event_up and event_dn else 1 if event_up else -1
            if req == phase:
                if armed != req:
                    cand_first, cand_n = None, 0  # yeni kurulum: aday dizisi baştan
                armed, armed_bar, arm_src = req, i, src(req)
        # Veri yoksa (3.4): "pass" 3.3 ile aynı (şart atlanır), "block" sinyali durdurur
        flow_up = not p.need_delta or ((not block) if not vol_ok else (delta_pct is not None and delta_pct > 0))
        flow_dn = not p.need_delta or ((not block) if not vol_ok else (delta_pct is not None and delta_pct < 0))
        delta_bypass = p.need_delta and not vol_ok and not block
        data_ok = not p.no_weak_data or d_class in ("A", "B")
        bull = i >= 1 and trend[i] == 1 and mid[i] > mid[i - 1] and c[i] > mid[i] and efficiency[i] >= MINEFF
        bear = i >= 1 and trend[i] == -1 and mid[i] < mid[i - 1] and c[i] < mid[i] and efficiency[i] >= MINEFF
        mom_up = sig_line[i] is not None and wave[i] > sig_line[i] and i >= 1 and wave[i] > wave[i - 1] and wave[i] > -EXTREME
        mom_dn = sig_line[i] is not None and wave[i] < sig_line[i] and i >= 1 and wave[i] < wave[i - 1] and wave[i] < EXTREME
        sess_ok = not p.session or session_ok(bars[i].t, asset)
        risk_unit = p.stop_k * a if a is not None else None
        risk_ok = risk_unit is not None and risk_unit <= p.max_stop_k * a
        common = ready and not locked and gap_ok and sess_ok and risk_ok and data_ok
        go_long = common and phase == 1 and armed == 1 and bull and mom_up and flow_up and htf_up and sc_up >= p.min_score
        go_short = common and phase == -1 and armed == -1 and bear and mom_dn and flow_dn and htf_dn and sc_dn >= p.min_score

        def fail(d: int) -> str:
            """Pine f_fail: eksik kontroller (varsayılan ayarlarda motorun uyguladıkları)."""
            fs = "" if sess_ok else " seans"
            fs += "" if (bull if d == 1 else bear) else " trend"
            fs += "" if (mom_up if d == 1 else mom_dn) else " momentum"
            fs += "" if (flow_up if d == 1 else flow_dn) else " delta(veri yok)" if not vol_ok else " delta"
            fs += "" if (htf_up if d == 1 else htf_dn) else " üst-periyot"
            fs += "" if risk_ok else " risk/hedef"
            scd = sc_up if d == 1 else sc_dn
            fs += "" if scd >= p.min_score else f" skor {scd}"
            fs += "" if data_ok else f" veri({d_class})"
            return fs

        cand_l = ready and not locked and gap_ok and phase == 1 and armed == 1 and not go_long
        cand_s = ready and not locked and gap_ok and phase == -1 and armed == -1 and not go_short
        if cand_l or cand_s:
            cd = 1 if cand_l else -1
            why_f = fail(cd)
            for k in st["blk"]:
                if f" {k}" in why_f:
                    st["blk"][k] += 1
            last_rej = {"t": bars[i].t, "dir": cd, "why": why_f.strip(), "setup": SRC_NAMES[arm_src] if arm_src >= 0 else "-"}
            if cand_first is None:
                cand_first = bars[i].t
            cand_n += 1
        if go_long or go_short:
            signal_epoch = epoch
            last_signal_bar = i
            sig_src = arm_src
            armed = 0
            sig_cand_n, cand_n, cand_first = cand_n, 0, None

        # Plan motoru (seçili çıkış modeli)
        if p.entry_next and plan is not None and plan.open and i == plan.start + 1:
            plan.set_ref(o[i])
        closed_now = False
        if plan is not None and plan.open and i > plan.start:
            out = plan.step(i, o[i], h[i], l[i], c[i], a, phase_changed)
            if out is not None:
                ev = Event(out["kind"], i, t=bars[i].t, t_close=t_close, dir=plan.d, plan_t=plan_t, entry=plan.ref,
                           sl=plan.stop, tp1=plan.tp1, tp2=plan.tp2, tp3=plan.tp3, score=plan_score,
                           setup=SRC_NAMES[plan_src] if plan_src >= 0 else "-", regime=reg_name(plan_reg, plan.d),
                           data=d_class, remaining=out["remaining"], reason=out["reason"], r_gross=out["r_gross"],
                           hits=out["hits"], reached=out["reached"], gap_fill=out["gap_fill"],
                           ambiguous=out["ambiguous"], src_bar=src_bar, src_20=src_20, **meta)
                res.events.append(ev)
                if out["kind"] == "exit":
                    plan_side = 0
                    closed_now = True
                    st["ambiguous"] += out["ambiguous"]
                    st["gap_fill"] += out["gap_fill"]
        if go_long or go_short:
            plan_side = plan_dir = 1 if go_long else -1
            unit = max(tick, round_tick(risk_unit, tick))
            plan = Plan(plan_dir, i, c[i], unit, tick, p.exit_model, p)
            plan_t = bars[i].t
            plan_score = sc_up if go_long else sc_dn
            plan_src = sig_src
            plan_reg = regime
            w = last_wick[plan_dir] is not None and i - last_wick[plan_dir] <= SETUP
            rt = last_ret[plan_dir] is not None and i - last_ret[plan_dir] <= SETUP
            db = last_dbl is not None and i - last_dbl <= SETUP
            fv = fv_touch[plan_dir] is not None and i - fv_touch[plan_dir] <= SETUP
            hist = age_hist[phase]
            meta = {"tags": ",".join(k for k, v in (("wick", w), ("retest", rt), ("double", db), ("fvg_touch", fv)) if v),
                    "trend_age": i - phase_bar if phase_bar is not None else None,
                    "trend_med": float(statistics.median(hist)) if hist else None,
                    "dvol": None if dir_vol[i] is None else round(dir_vol[i], 4), "cand_n": sig_cand_n,
                    "delta_bypass": delta_bypass}
            st["bypass_delta"] += delta_bypass
            res.events.append(Event("entry", i, t=bars[i].t, t_close=t_close, dir=plan_dir, plan_t=plan_t, entry=plan.ref,
                                    sl=plan.stop, tp1=plan.tp1, tp2=plan.tp2, tp3=plan.tp3, score=plan_score,
                                    setup=SRC_NAMES[plan_src] if plan_src >= 0 else "-", regime=reg_name(regime, plan_dir),
                                    data=d_class, remaining=1.0, reason="signal", src_bar=src_bar, src_20=src_20,
                                    stage="provisional" if p.entry_next else "final", **meta))

        if i == n - 1:
            res.last = {
                "t": bars[i].t, "close": c[i], "phase": phase, "trend": trend[i], "macro": macro_side[i],
                "votes": f"{up_n}↑ {dn_n}↓ / {voters}", "delta_pct": None if delta_pct is None else round(delta_pct, 1),
                "data": d_class, "regime": reg_name(regime, trend[i]), "score_up": sc_up, "score_dn": sc_dn,
                "armed": armed, "session": sess_ok, "plan": plan_dir if plan is not None and plan.open else 0,
                "closed_now": closed_now, "src_bar": src_bar, "src_20": src_20, "last_rej": last_rej,
                "cand_n": cand_n, "cand_first": cand_first,
                "trend_age": i - phase_bar if phase_bar is not None and phase != 0 else None,
                "trend_med": float(statistics.median(age_hist[phase])) if phase != 0 and age_hist[phase] else None,
                "dvol": None if dir_vol[i] is None else round(dir_vol[i], 3),
                "fvg_active": sum(1 for g in fvl if g["alive"]),
            }
    return res


def model_name(code: str) -> str:
    return MODEL_NAMES.get(code, MODEL_NAMES["A"])
