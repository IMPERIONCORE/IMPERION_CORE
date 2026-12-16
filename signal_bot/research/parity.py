"""Pine ↔ Python eşleşme testi: aynı mumlarda TradingView'deki 3.4 sinyalleri ile Python motorunun sinyalleri.

TradingView'de: grafik 1 saat, göstergede Delta kaynağı = "Sadece tahmin (CLV)" (Python'da 5 dk verisi yoksa da CLV
kullanılır; iki taraf aynı veriyi görür). Grafik verisini dışa aktarın (Chart → Export chart data): sütunlar time, open, high,
low, close, Volume, "Yön (+1 / -1)", "Sinyal skoru" ... Sinyal skoru dolu olan mum = sinyal; yön = o mumdaki "Yön".

Kullanım: python -m research.parity export.csv --asset crypto [--tick 0.01] [--warmup 500]
Üst periyot mumları 1 saatlikten UTC ile toplanır (kripto için TradingView ile aynı sınırlar). İlk --warmup mum
karşılaştırılmaz (iki tarafın geçmiş başlangıcı farklı olabilir).
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone

from app.engine.indicator import Bar, Params, run
from research.data import htfs_from


def _t(x: str) -> int:
    x = x.strip()
    if x.lstrip("-").isdigit():
        t = int(x)
        return t // 1000 if t > 10**11 else t
    return int(datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp())


def load_export(path: str) -> tuple[list[Bar], dict[int, int]]:
    """TradingView dışa aktarma CSV'si: mumlar ve sinyaller {mum açılış zamanı: yön}."""
    bars, sigs = [], {}
    with open(path, encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        cols = {c.lower().strip(): c for c in rd.fieldnames or []}
        vol = next((cols[c] for c in cols if c.startswith("volume")), None)
        dirc = next((cols[c] for c in cols if c.startswith("yön")), None)
        scc = next((cols[c] for c in cols if c.startswith("sinyal skoru")), None)
        for row in rd:
            t = _t(row[cols["time"]])
            bars.append(Bar(t, float(row[cols["open"]]), float(row[cols["high"]]), float(row[cols["low"]]),
                            float(row[cols["close"]]), float(row[vol] or 0) if vol else 0.0))
            sc = (row.get(scc) or "").strip() if scc else ""
            if sc and sc.lower() != "nan" and dirc:
                sigs[t] = int(float(row[dirc]))
    return bars, sigs


def compare(bars: list[Bar], tv: dict[int, int], asset: str, tick: float, warmup: int, p: Params | None = None) -> dict:
    res = run(bars, [], htfs_from(bars), tick, asset, p or Params())
    py = {e.t: e.dir for e in res.events if e.kind == "entry"}
    t0 = bars[min(warmup, len(bars) - 1)].t
    tv_c = {t: d for t, d in tv.items() if t >= t0}
    py_c = {t: d for t, d in py.items() if t >= t0}
    both = sorted(set(tv_c) & set(py_c))
    same = [t for t in both if tv_c[t] == py_c[t]]
    union = set(tv_c) | set(py_c)
    return {"tv": len(tv_c), "python": len(py_c), "match": len(same), "dir_diff": [t for t in both if tv_c[t] != py_c[t]],
            "tv_only": sorted(set(tv_c) - set(py_c)), "python_only": sorted(set(py_c) - set(tv_c)),
            "rate": round(len(same) / len(union), 3) if union else 1.0}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export")
    ap.add_argument("--asset", default="crypto", choices=["crypto", "nas", "other"])
    ap.add_argument("--tick", type=float, default=0.01)
    ap.add_argument("--warmup", type=int, default=500)
    a = ap.parse_args(argv)
    bars, tv = load_export(a.export)
    r = compare(bars, tv, a.asset, a.tick, a.warmup)
    fmt = lambda ts: ", ".join(datetime.fromtimestamp(t, timezone.utc).strftime("%m-%d %H:%M") for t in ts[:10])
    print(f"TradingView {r['tv']} sinyal • Python {r['python']} • eşleşen {r['match']} • oran {r['rate']}")
    if r["dir_diff"]:
        print("Yön farkı:", fmt(r["dir_diff"]))
    if r["tv_only"]:
        print("Yalnız TradingView:", fmt(r["tv_only"]))
    if r["python_only"]:
        print("Yalnız Python:", fmt(r["python_only"]))
    return 0 if r["rate"] == 1.0 else 1


if __name__ == "__main__":
    sys.exit(main())
