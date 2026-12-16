"""Olay defteri: işlenen her sinyal olayı JSON satırı olarak DATA_DIR/journal.jsonl dosyasına yazılır.

Kaynaklar: engine (Python motoru, cTrader verisi), tv (TradingView alarmı, işlem yapılır), paper (TradingView kâğıt alarmı:
yalnız kayıt, Telegram ve emir yok). Defter, alarm eşleşme denetiminin (app/audit.py) girdisidir.
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Iterator

from .signals import Signal

log = logging.getLogger("journal")

FIELDS = ("event", "id", "symbol", "tf", "direction", "stage", "plan_time", "time", "entry", "sl", "tp1", "tp2", "tp3",
          "remaining", "reached", "hits", "reason", "r_gross", "r_net", "gap_fill", "ambiguous", "tags", "trend_age",
          "trend_med", "dvol", "cand_n", "src_bar", "src_20", "src_prof", "delta_bypass", "setup", "score", "data",
          "model", "version")


def record(sig: Signal, source: str) -> dict:
    rec = {"ts": int(time.time()), "src": source}
    for k in FIELDS:
        v = getattr(sig, k, None)
        if v not in (None, "", False):
            rec[k] = v
    return rec


class Journal:
    MAX_BYTES = 8_000_000  # aşılırsa eski yarısı atılır

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "journal.jsonl")
        try:
            os.makedirs(data_dir, exist_ok=True)
        except OSError:
            pass

    def add(self, sig: Signal, source: str) -> None:
        if sig.event == "test":
            return
        try:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record(sig, source), ensure_ascii=False, separators=(",", ":")) + "\n")
            if os.path.getsize(self.path) > self.MAX_BYTES:
                self._trim()
        except OSError as exc:
            log.warning("Defter yazılamadı: %s", type(exc).__name__)

    def _trim(self) -> None:
        with open(self.path, encoding="utf-8") as fh:
            lines = fh.readlines()
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.writelines(lines[len(lines) // 2:])

    def __iter__(self) -> Iterator[dict]:
        return iter(read(self.path))


def read(path: str) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return out
