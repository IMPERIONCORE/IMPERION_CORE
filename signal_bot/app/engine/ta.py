"""Pine Script ta.* fonksiyonlarının Python karşılıkları (None = Pine'daki na)."""
from __future__ import annotations

import math
from typing import Sequence

Series = list  # list[float | None]


def nz(x: float | None, d: float = 0.0) -> float:
    return d if x is None or (isinstance(x, float) and math.isnan(x)) else x


def sma(src: Sequence[float | None], n: int) -> Series:
    out: Series = [None] * len(src)
    for i in range(n - 1, len(src)):
        w = src[i - n + 1:i + 1]
        if all(x is not None for x in w):
            out[i] = sum(w) / n
    return out


def msum(src: Sequence[float | None], n: int) -> Series:
    """math.sum(x, n): pencerede na varsa na."""
    out: Series = [None] * len(src)
    for i in range(n - 1, len(src)):
        w = src[i - n + 1:i + 1]
        if all(x is not None for x in w):
            out[i] = sum(w)
    return out


def rma(src: Sequence[float | None], n: int) -> Series:
    """ta.rma: ilk değer SMA, sonra (x + (n-1)*önceki) / n."""
    out: Series = [None] * len(src)
    s = sma(src, n)
    prev = None
    for i, x in enumerate(src):
        if prev is None:
            prev = s[i]
        elif x is not None:
            prev = (x + (n - 1) * prev) / n
        out[i] = prev
    return out


def ema(src: Sequence[float | None], n: int) -> Series:
    """ta.ema: ilk değer SMA, sonra alpha * x + (1 - alpha) * önceki."""
    out: Series = [None] * len(src)
    s = sma(src, n)
    a = 2.0 / (n + 1.0)
    prev = None
    for i, x in enumerate(src):
        if prev is None:
            prev = s[i]
        elif x is not None:
            prev = a * x + (1 - a) * prev
        out[i] = prev
    return out


def true_range(high: Sequence[float], low: Sequence[float], close: Sequence[float]) -> Series:
    out: Series = []
    for i in range(len(close)):
        if i == 0:
            out.append(high[i] - low[i])
        else:
            pc = close[i - 1]
            out.append(max(high[i] - low[i], abs(high[i] - pc), abs(low[i] - pc)))
    return out


def atr(high, low, close, n: int) -> Series:
    return rma(true_range(high, low, close), n)


def rsi(close: Sequence[float], n: int) -> Series:
    up: Series = [None]
    dn: Series = [None]
    for i in range(1, len(close)):
        ch = close[i] - close[i - 1]
        up.append(max(ch, 0.0))
        dn.append(max(-ch, 0.0))
    ru, rd = rma(up, n), rma(dn, n)
    out: Series = []
    for u, d in zip(ru, rd):
        if u is None or d is None:
            out.append(None)
        elif d == 0:
            out.append(100.0)
        elif u == 0:
            out.append(0.0)
        else:
            out.append(100.0 - 100.0 / (1.0 + u / d))
    return out


def highest(src: Sequence[float], n: int) -> Series:
    return [max(src[i - n + 1:i + 1]) if i >= n - 1 else None for i in range(len(src))]


def lowest(src: Sequence[float], n: int) -> Series:
    return [min(src[i - n + 1:i + 1]) if i >= n - 1 else None for i in range(len(src))]


def percentrank(src: Sequence[float | None], n: int) -> Series:
    """ta.percentrank: önceki n değerden şimdikine eşit ya da küçük olanların yüzdesi."""
    out: Series = [None] * len(src)
    for i in range(n, len(src)):
        x = src[i]
        w = src[i - n:i]
        if x is None or any(y is None for y in w):
            continue
        out[i] = 100.0 * sum(1 for y in w if y <= x) / n
    return out


def pivots(src: Sequence[float], left: int, right: int, high: bool) -> Series:
    """ta.pivothigh / pivotlow: değer, pivot mumundan `right` mum sonra (onaylandığı mumda) döner."""
    out: Series = [None] * len(src)
    for i in range(left + right, len(src)):
        c = i - right
        v = src[c]
        lw = src[c - left:c]
        rw = src[c + 1:i + 1]
        if high:
            ok = all(v > x for x in lw) and all(v >= x for x in rw)
        else:
            ok = all(v < x for x in lw) and all(v <= x for x in rw)
        if ok:
            out[i] = v
    return out


def shift(src: Sequence, k: int = 1) -> Series:
    return [None] * k + list(src[:-k]) if k > 0 else list(src)


def pine_round(x: float) -> int:
    """math.round: yarım değerler yukarı."""
    return int(math.floor(x + 0.5))


def round_tick(x: float, tick: float) -> float:
    return round(round(x / tick) * tick, 10)
