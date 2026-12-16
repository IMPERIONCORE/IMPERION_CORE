"""3. ve 4. aşama deneyleri: tek seferde tek değişken; her model kendi plan kilidiyle; aynı girişlerde karşılaştırma;
ileriye dönük dönemler ve haftalık bootstrap karar kuralı. Puan eşiği (55) sabit kalır.

Kullanım (signal_bot klasöründen):
    python -m research.experiments                      # depodaki örnek veri (tests/fixtures)
    python -m research.experiments --data btc=VERI.csv --dev 12 --test 3 --step 3 --out rapor.md
Veri: CSV (t,o,h,l,c,v; t epoch sn UTC) ya da cTrader get_trendbars JSON klasörü. Sıfır maliyet, 1R sabit.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace

from app.engine.indicator import Params
from research.backtest import ASSETS, backtest, breakdown, fmt_breakdown, metrics, same_entries
from research.data import load
from research.stats import bootstrap_decision, folds, in_window

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(HERE, "tests", "fixtures")

# Referans: 3.3 varsayılanı. Her aday yalnız bir değişkeni değiştirir.
CANDIDATES: list[tuple[str, dict]] = [
    ("B başabaş", {"exit_model": "B"}),
    ("C dengeli 33/33/34", {"exit_model": "C"}),
    ("D takip 25/25/50", {"exit_model": "D"}),
    ("E uç takip 25/25/50", {"exit_model": "E"}),
    ("Veri kalitesi engeli (C/D'de giriş yok)", {"no_weak_data": True}),
    ("Veri yoksa: engelle", {"no_data": "block"}),
]


def run_symbol(name: str, path: str, args) -> list[str]:
    asset, tick = ASSETS.get(name, ("other", 0.01))
    bars = load(path)
    if len(bars) < 300:
        return [f"## {name}: veri yetersiz ({len(bars)} mum)"]
    out = [f"## {name.upper()} • {len(bars)} mum • varlık {asset}"]
    base = Params()
    ref_res, ref = backtest(bars, asset, tick, base)
    out.append(f"Referans (3.3, model A) : {metrics(ref).row()}")
    out.append(fmt_breakdown(breakdown(ref)))
    st = ref_res.stats
    if st:
        res_n = st["fv_win"] + st["fv_loss"]
        out.append(f"  FVG: üzerine yazılan {st['fv_overwrite']} • aynı mumda tam dolum {st['fv_full_same']} • ilk temasa ort. "
                   f"{st['fv_touch_bars'] / max(1, st['fv_touch_n']):.1f} mum • ilk temastan sonra 1R'den önce stop "
                   f"%{100 * st['fv_loss'] / max(1, res_n):.0f} ({res_n})")
        out.append(f"  Elenen aday (mum): " + " • ".join(f"{k} {v}" for k, v in st["blk"].items()))
    out.append("")
    out.append("### Ayrı çalıştırma (her aday kendi plan kilidiyle)")
    results = {}
    for label, change in CANDIDATES:
        _, tr = backtest(bars, asset, tick, replace(base, **change))
        results[label] = tr
        out.append(f"{label:42s}: {metrics(tr).row()}")
    out.append("")
    out.append("### Aynı girişlerde çıkış modelleri (referans girişleri, kilitsiz)")
    for mdl in "ABCDE":
        tr = same_entries(bars, ref_res, tick, base, mdl)
        out.append(f"Model {mdl}{' (referans)' if mdl == 'A' else '':12s}: {metrics(tr).row()}")
    out.append("")
    t_start, t_end = bars[0].t, bars[-1].t + 3600
    fs = folds(t_start, t_end, args.dev, args.test, args.step)
    out.append(f"### İleriye dönük dönemler ({args.dev} ay geliştirme / {args.test} ay sınama / {args.step} ay adım)")
    if not fs:
        out.append(f"Veri bu pencere için kısa ({(t_end - t_start) / 86400 / 30.4:.1f} ay). Daha uzun veri verin ya da "
                   "--dev / --test değerlerini küçültün (sonuç yalnız gösterge olur).")
    for label, tr in results.items():
        lines = []
        for d0, t0, t1 in fs:
            a, b = in_window(ref, t0, t1), in_window(tr, t0, t1)
            dec = bootstrap_decision(ref, tr, t0, t1, iters=args.iters)
            lines.append(f"  sınama {_d(t0)}–{_d(t1)}: referans {sum(x.r for x in a):+.2f}R ({len(a)}) • aday "
                         f"{sum(x.r for x in b):+.2f}R ({len(b)}) • haftalık fark %95 [{dec.lo:+.2f}, {dec.hi:+.2f}] • "
                         f"düşüş {dec.ref_dd:.1f} → {dec.cand_dd:.1f}R • {dec.verdict.split(':')[0]}")
        if fs:
            out.append(f"{label}:")
            out.extend(lines)
    out.append("")
    out.append("### Tüm dönem bootstrap kararı (aynı haftalar, aday − referans)")
    for label, tr in results.items():
        dec = bootstrap_decision(ref, tr, t_start, t_end, iters=args.iters)
        out.append(f"{label:42s}: haftalık fark ort {dec.diff_mean:+.3f}R, %95 [{dec.lo:+.3f}, {dec.hi:+.3f}] "
                   f"({dec.weeks} hafta) • düşüş {dec.ref_dd:.1f} → {dec.cand_dd:.1f}R • {dec.verdict}")
    out.append("")
    return out


def _d(t: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", action="append", default=[], help="sembol=yol (btc, xau, nas); tekrar edilebilir")
    ap.add_argument("--dev", type=int, default=12)
    ap.add_argument("--test", type=int, default=3)
    ap.add_argument("--step", type=int, default=3)
    ap.add_argument("--iters", type=int, default=10000)
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    data = dict(x.split("=", 1) for x in args.data) or {n: os.path.join(FIX, f"{n}_h1.csv.gz") for n in ("btc", "xau", "nas")}
    lines = ["# IMPERION X Pro 3.4 • deney raporu", "",
             "Sıfır maliyet, sabit 1R, puan eşiği 55. Tek seferde tek değişken. HTF mumları 1 saatlikten UTC ile toplanır; "
             "5 dk verisi verilmezse delta CLV tahminidir (canlı motor 5 dk kullanır: sonuçlar buna göre zayıf kanıttır).", ""]
    for name, path in data.items():
        lines += run_symbol(name, path, args)
    text = "\n".join(lines)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
