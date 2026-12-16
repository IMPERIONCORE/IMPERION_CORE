"""Kâğıt plan / alarm eşleşme denetimi (defter: DATA_DIR/journal.jsonl).

Kullanım: python -m research.match_alerts journal.jsonl [--min 30] [--map '{"BTCUSDT":"BITCOIN"}']
Sonuç DURDUR ise (eksik, çift ya da eşleşmeyen kayıt) yeni sürüm yayına alınmaz. Canlı servisteki karşılığı: /audit/<token>.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.audit import MIN_PLANS, audit, summary
from app.config import DEFAULT_SYMBOL_MAP
from app.journal import read


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("journal")
    ap.add_argument("--min", type=int, default=MIN_PLANS)
    ap.add_argument("--map", default="", help="TradingView sembolü → cTrader adı (JSON)")
    ap.add_argument("--json", action="store_true", help="tam raporu JSON olarak yaz")
    a = ap.parse_args(argv)
    smap = dict(DEFAULT_SYMBOL_MAP)
    if a.map:
        smap.update({k.upper(): v for k, v in json.loads(a.map).items()})
    rep = audit(read(a.journal), smap, a.min)
    print(json.dumps(rep, ensure_ascii=False, indent=1) if a.json else summary(rep))
    return 1 if rep["verdict"] == "DURDUR" else 0


if __name__ == "__main__":
    sys.exit(main())
