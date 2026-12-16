"""Altın kayıt: 3.3 motorunun varsayılan çıktısı (tests/fixtures/golden_33.json.gz).

3.4 eklemeleri yalnız etiket ve kayıt ekler; varsayılan ayarlarda sinyal, seviye ve sonuçlar aynı kalmalı.
Yeniden üretmek (yalnızca bilinçli bir sinyal değişikliğinde): python -m tests.golden
"""
from __future__ import annotations

import gzip
import json
import os

from app.engine.indicator import Params, run
from research.data import htfs_from, load_csv

HERE = os.path.dirname(__file__)
FIX = os.path.join(HERE, "fixtures")
CASES = [("btc", "crypto", 0.01), ("xau", "other", 0.01), ("nas", "nas", 0.01)]
CORE = ("kind", "i", "t", "dir", "plan_t", "entry", "sl", "tp1", "tp2", "tp3", "score", "setup", "regime", "data",
        "remaining", "reason", "r_gross")


def snapshot() -> dict:
    out = {}
    for name, asset, tick in CASES:
        bars = load_csv(os.path.join(FIX, f"{name}_h1.csv.gz"))
        htfs = htfs_from(bars)
        for model in "ABCD":
            res = run(bars, [], htfs, tick, asset, Params(exit_model=model))
            out[f"{name}-{model}"] = [[getattr(e, k) for k in CORE] for e in res.events]
    return out


def load_golden() -> dict:
    with gzip.open(os.path.join(FIX, "golden_33.json.gz"), "rt", encoding="utf-8") as fh:
        return json.load(fh)


if __name__ == "__main__":
    with gzip.open(os.path.join(FIX, "golden_33.json.gz"), "wt", encoding="utf-8") as fh:
        json.dump(snapshot(), fh, ensure_ascii=False, separators=(",", ":"))
    print("golden_33.json.gz yazıldı")
