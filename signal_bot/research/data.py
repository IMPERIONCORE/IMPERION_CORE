"""Mum verisi: CSV okuma / yazma ve UTC'ye göre üst periyot toplama.

CSV biçimi (başlık satırı isteğe bağlı): t,o,h,l,c,v — t açılış zamanı, epoch saniye (UTC).
.gz uzantılı dosyalar doğrudan okunur. cTrader trendbar JSON'u (get_trendbars yanıtı) da okunur.
"""
from __future__ import annotations

import csv
import glob
import gzip
import io
import json
import os
from typing import Callable, Iterable

from app.engine.indicator import Bar

H4: Callable[[int], int] = lambda t: t - t % 14400
D1: Callable[[int], int] = lambda t: t - t % 86400
# Haftalık mum pazartesi 00:00 UTC'de başlar (1970-01-01 perşembe: +3 gün kaydırılır)
W1: Callable[[int], int] = lambda t: t - (t + 3 * 86400) % (7 * 86400)


def _open(path: str, mode: str = "rt"):
    return gzip.open(path, mode, encoding="utf-8") if path.endswith(".gz") else open(path, mode, encoding="utf-8")


def load_csv(path: str) -> list[Bar]:
    out: dict[int, Bar] = {}
    with _open(path) as fh:
        for row in csv.reader(fh):
            if not row or not row[0].strip().lstrip("-").isdigit():
                continue  # başlık / boş satır
            t = int(row[0])
            if t > 10**11:  # milisaniye verilmişse
                t //= 1000
            out[t] = Bar(t, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]) if len(row) > 5 else 0.0)
    return [out[t] for t in sorted(out)]


def save_csv(path: str, bars: Iterable[Bar]) -> None:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["t", "o", "h", "l", "c", "v"])
    for b in bars:
        w.writerow([b.t, repr(b.o), repr(b.h), repr(b.l), repr(b.c), repr(b.v)])
    with _open(path, "wt") as fh:
        fh.write(buf.getvalue())


def load_ctrader_json(pattern: str) -> list[Bar]:
    """cTrader get_trendbars yanıt dosyaları (fiyatlar 1/100000)."""
    out: dict[int, Bar] = {}
    for f in glob.glob(pattern):
        with open(f, encoding="utf-8") as fh:
            for b in json.load(fh)["trendbars"]:
                t = int(b["timestamp"]) // 1000
                out[t] = Bar(t, b["open"] / 1e5, b["high"] / 1e5, b["low"] / 1e5, b["close"] / 1e5, float(b.get("volume", 0)))
    return [out[t] for t in sorted(out)]


def load(path: str) -> list[Bar]:
    if os.path.isdir(path):
        return load_ctrader_json(os.path.join(path, "*.txt")) or load_ctrader_json(os.path.join(path, "*.json"))
    return load_csv(path)


def aggregate(bars: list[Bar], key: Callable[[int], int], drop_last: bool = True) -> list[Bar]:
    """Mumları üst periyoda toplar. drop_last: son (henüz kapanmamış olabilecek) dönem atılır."""
    out: list[Bar] = []
    for b in bars:
        k = key(b.t)
        if out and out[-1].t == k:
            x = out[-1]
            x.h, x.l, x.c, x.v = max(x.h, b.h), min(x.l, b.l), b.c, x.v + b.v
        else:
            out.append(Bar(k, b.o, b.h, b.l, b.c, b.v))
    return out[:-1] if drop_last and out else out


def htfs_from(bars: list[Bar]) -> list[list[Bar]]:
    """1 saatlik mumlardan 4 saatlik, günlük ve haftalık mumlar (UTC)."""
    return [aggregate(bars, H4), aggregate(bars, D1), aggregate(bars, W1)]
