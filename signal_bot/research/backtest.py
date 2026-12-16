"""Geriye dönük test: motor olaylarından işlem listesi ve ölçütler (sıfır maliyet, sabit 1R).

Ölçütler: işlem, toplam / ortalama R, kârlı %, kâr faktörü, en büyük düşüş, en uzun kayıp serisi, aylık R, ortalama süre,
TP1 sonrası geri verilen R (yaklaşık), etiket / trend yaşı / yönlü oynaklık kırılımları.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from app.engine.indicator import Bar, Params, Plan, Result, run
from research.data import htfs_from

ASSETS = {"btc": ("crypto", 0.01), "xau": ("other", 0.01), "nas": ("nas", 0.01)}


@dataclass
class Trade:
    plan_t: int  # sinyal mumu açılışı (sn)
    exit_t: int
    dir: int
    r: float
    reason: str
    bars: int
    reached: int
    setup: str = ""
    score: int = 0
    tags: str = ""
    trend_age: int | None = None
    trend_med: float | None = None
    dvol: float | None = None
    model: str = "A"


@dataclass
class Metrics:
    n: int = 0
    total: float = 0.0
    avg: float = 0.0
    win: float = 0.0
    pf: float | None = None
    max_dd: float = 0.0
    loss_streak: int = 0
    avg_bars: float = 0.0
    given_back: float = 0.0  # TP1'e ulaşan işlemlerde (ulaşılan hedef R − sonuç R) ortalaması
    monthly: dict = field(default_factory=dict)

    def row(self) -> str:
        pf = "∞" if self.pf is None and self.total > 0 else "—" if self.pf is None else f"{self.pf:.2f}"
        return (f"{self.n:4d} işlem • {self.total:+7.2f}R • ort {self.avg:+.3f}R • kârlı %{self.win:4.1f} • KF {pf:>5} • "
                f"düşüş −{self.max_dd:.1f}R • kayıp serisi {self.loss_streak} • süre {self.avg_bars:.0f} mum • "
                f"TP1 sonrası geri {self.given_back:.2f}R")


def trades_from(res: Result, model: str = "A") -> list[Trade]:
    entries = {e.plan_t: e for e in res.events if e.kind == "entry"}
    out = []
    for e in res.events:
        if e.kind != "exit" or e.r_gross is None:
            continue
        en = entries.get(e.plan_t)
        out.append(Trade(e.plan_t, e.t, e.dir, float(e.r_gross), e.reason, e.i - (en.i if en else e.i), e.reached,
                         e.setup, e.score, en.tags if en else "", en.trend_age if en else None,
                         en.trend_med if en else None, en.dvol if en else None, model))
    return out


def month(t: int) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m")


def metrics(trades: list[Trade]) -> Metrics:
    m = Metrics(n=len(trades))
    if not trades:
        return m
    rs = [t.r for t in trades]
    m.total = sum(rs)
    m.avg = m.total / m.n
    m.win = 100.0 * sum(1 for r in rs if r > 0) / m.n
    pos, neg = sum(r for r in rs if r > 0), -sum(r for r in rs if r < 0)
    m.pf = pos / neg if neg > 0 else None
    eq = peak = 0.0
    streak = 0
    for t in sorted(trades, key=lambda x: x.exit_t):
        eq += t.r
        peak = max(peak, eq)
        m.max_dd = max(m.max_dd, peak - eq)
        streak = streak + 1 if t.r < 0 else 0
        m.loss_streak = max(m.loss_streak, streak)
        m.monthly[month(t.plan_t)] = round(m.monthly.get(month(t.plan_t), 0.0) + t.r, 3)
    m.avg_bars = sum(t.bars for t in trades) / m.n
    gb = [max(0.0, t.reached - t.r) for t in trades if t.reached >= 1]
    m.given_back = sum(gb) / len(gb) if gb else 0.0
    return m


def breakdown(trades: list[Trade]) -> dict[str, dict[str, tuple[int, float]]]:
    """Etiket, trend yaşı ve yönlü oynaklık gruplarına göre (işlem, ortalama R). Yalnız raporlama içindir."""
    def add(d: dict, k: str, r: float) -> None:
        n, s = d.get(k, (0, 0.0))
        d[k] = (n + 1, s + r)

    tag, age, dv, setup = {}, {}, {}, {}
    for t in trades:
        tg = set(t.tags.split(",")) if t.tags else set()
        add(tag, "fitil + test" if {"wick", "retest"} <= tg else "kırıp test" if "retest" in tg else
            "fitil reddi" if "wick" in tg else "etiketsiz", t.r)
        if "double" in tg:
            add(tag, "çifte olay", t.r)
        if "fvg_touch" in tg:
            add(tag, "FVG teması", t.r)
        if t.trend_age is None or not t.trend_med:
            add(age, "bilinmiyor", t.r)
        else:
            q = t.trend_age / t.trend_med
            add(age, "genç (<%50)" if q < 0.5 else "olgun (%50-100)" if q <= 1 else "yaşlı (>medyan)", t.r)
        if t.dvol is None:
            add(dv, "veri yok", t.r)
        else:
            x = t.dir * t.dvol
            add(dv, "lehte (>+0.2)" if x > 0.2 else "aleyhte (<-0.2)" if x < -0.2 else "nötr", t.r)
        add(setup, t.setup, t.r)
    fmt = lambda d: {k: (n, round(s / n, 3)) for k, (n, s) in sorted(d.items())}
    return {"etiket": fmt(tag), "trend yaşı": fmt(age), "yönlü oynaklık": fmt(dv), "kurulum": fmt(setup)}


def run_bars(bars: list[Bar], asset: str, tick: float, p: Params, sub: list[Bar] | None = None) -> Result:
    return run(bars, sub or [], htfs_from(bars), tick, asset, p)


def backtest(bars: list[Bar], asset: str, tick: float, p: Params) -> tuple[Result, list[Trade]]:
    res = run_bars(bars, asset, tick, p)
    return res, trades_from(res, p.exit_model)


def same_entries(bars: list[Bar], res: Result, tick: float, p: Params, model: str) -> list[Trade]:
    """Aynı girişlerde çıkış modeli: referans çalıştırmanın her girişi, kilit ve yeni sinyalden bağımsız olarak
    seçilen modelle sonuna kadar izlenir (Pine'daki "aynı girişler" tablosunun kilitsiz hâli)."""
    pm = replace(p, exit_model=model)
    atr = res.series["atr"]
    pc = res.series["phase_changed"]
    out = []
    for e in res.events:
        if e.kind != "entry":
            continue
        unit = abs(e.entry - e.sl)
        pl = Plan(e.dir, e.i, e.entry, unit, tick, model, pm)
        for i in range(e.i + 1, len(bars)):
            b = bars[i]
            if pm.entry_next and i == e.i + 1:
                pl.set_ref(b.o)
            o = pl.step(i, b.o, b.h, b.l, b.c, atr[i], pc[i])
            if o is not None and o["kind"] == "exit":
                out.append(Trade(e.plan_t, b.t, e.dir, o["r_gross"], o["reason"], i - e.i, o["reached"], e.setup,
                                 e.score, e.tags, e.trend_age, e.trend_med, e.dvol, model))
                break
    return out


def fmt_breakdown(bd: dict) -> str:
    lines = []
    for sec, d in bd.items():
        lines.append(f"  {sec}: " + " • ".join(f"{k} {n} işlem {r:+.2f}R" for k, (n, r) in d.items()))
    return "\n".join(lines)

