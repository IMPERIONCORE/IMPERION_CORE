"""İleriye dönük dönemler ve haftalık bootstrap karar kuralı (Ar-Ge raporu, test ve yayın kararı)."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timezone

from research.backtest import Trade, metrics

WEEK = 7 * 86400


def _months_add(t: int, k: int) -> int:
    d = datetime.fromtimestamp(t, timezone.utc)
    y, m = divmod(d.month - 1 + k, 12)
    return int(datetime(d.year + y, m + 1, 1, tzinfo=timezone.utc).timestamp())


def folds(start: int, end: int, dev: int = 12, test: int = 3, step: int = 3) -> list[tuple[int, int, int]]:
    """(geliştirme başı, sınama başı, sınama sonu) üçlüleri; ay başlarına hizalı. Parametre seçimi yapılmaz:
    geliştirme dönemi yalnız insan incelemesine ayrılır, ölçüm sınama dönemlerinde yapılır."""
    first = _months_add(start, 1) if datetime.fromtimestamp(start, timezone.utc).day > 1 else start
    out = []
    k = 0
    while True:
        d0 = _months_add(first, k)
        t0 = _months_add(d0, dev)
        t1 = _months_add(t0, test)
        if t1 > end:
            break
        out.append((d0, t0, t1))
        k += step
    return out


def in_window(trades: list[Trade], t0: int, t1: int) -> list[Trade]:
    """Sınırı geçen açık plan, girişinin olduğu dönemde bir kez sayılır."""
    return [t for t in trades if t0 <= t.plan_t < t1]


def weekly(trades: list[Trade], t0: int, t1: int) -> list[float]:
    n = max(1, (t1 - t0 + WEEK - 1) // WEEK)
    w = [0.0] * n
    for t in trades:
        if t0 <= t.plan_t < t1:
            w[min(n - 1, (t.plan_t - t0) // WEEK)] += t.r
    return w


@dataclass
class Decision:
    diff_mean: float
    lo: float
    hi: float
    ref_dd: float
    cand_dd: float
    ref_avg: float
    cand_avg: float
    weeks: int
    verdict: str


def bootstrap_decision(ref: list[Trade], cand: list[Trade], t0: int, t1: int, iters: int = 10000,
                       seed: int = 7) -> Decision:
    """Aday − referans haftalık toplam R farkı; aynı haftalar birlikte yeniden örneklenir (%95 yüzdelik aralık).

    Karar: aralık sıfırı içeriyorsa üstünlük ertelenir; ortalama artarken düşüş büyüyorsa varsayılan değişmez.
    """
    wr, wc = weekly(ref, t0, t1), weekly(cand, t0, t1)
    diff = [c - r for r, c in zip(wr, wc)]
    rng = random.Random(seed)
    n = len(diff)
    means = sorted(sum(diff[rng.randrange(n)] for _ in range(n)) / n for _ in range(iters))
    lo, hi = means[int(0.025 * iters)], means[int(0.975 * iters) - 1]
    mr, mc = metrics(in_window(ref, t0, t1)), metrics(in_window(cand, t0, t1))
    if lo <= 0 <= hi:
        verdict = "ERTELE: farkın %95 aralığı sıfırı içeriyor; varsayılan (3.3) kalır"
    elif hi < 0:
        verdict = "REDDET: aday referanstan kötü"
    elif mc.max_dd > mr.max_dd:
        verdict = "REDDET: ortalama artıyor ama düşüş büyüyor; varsayılan kalır"
    else:
        verdict = "KABUL ADAYI: fark sıfırdan büyük ve düşüş büyümüyor (görülmemiş dönemde bir kez daha sınayın)"
    return Decision(sum(diff) / n if n else 0.0, lo, hi, mr.max_dd, mc.max_dd, mr.avg, mc.avg, n, verdict)
