"""Küçük JSON durum dosyası: işlenen alarmlar, açık pozisyon eşlemesi, gün başı bakiyesi, cTrader token'ları.

Railway'de kalıcı olması için servise /data yoluna bir Volume bağlayın.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import Any

log = logging.getLogger("store")


class Store:
    MAX_KEYS = 1000

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "state.json")
        self.data: dict[str, Any] = {"processed": [], "positions": {}, "day": {}, "tokens": {}}
        try:
            os.makedirs(data_dir, exist_ok=True)
            if os.path.exists(self.path):
                with open(self.path, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    self.data.update(loaded)
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Durum dosyası okunamadı (%s); boş başlıyor", type(exc).__name__)

    def save(self) -> None:
        try:
            d = os.path.dirname(self.path)
            fd, tmp = tempfile.mkstemp(dir=d, prefix=".state-")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Durum kaydedilemedi: %s", type(exc).__name__)

    # İşlenen alarmlar (aynı alarm iki kez gelirse ikinci kez işlem yapılmaz)
    def seen(self, key: str) -> bool:
        return key in self.data["processed"]

    def mark(self, key: str) -> None:
        p = self.data["processed"]
        p.append(key)
        if len(p) > self.MAX_KEYS:
            del p[: len(p) - self.MAX_KEYS]
        self.save()

    # Pozisyon eşlemesi: sinyal id -> cTrader pozisyon bilgisi
    @property
    def positions(self) -> dict[str, dict]:
        return self.data["positions"]

    def put_position(self, sid: str, info: dict) -> None:
        self.data["positions"][sid] = info
        self.save()

    def drop_position(self, sid: str) -> None:
        if self.data["positions"].pop(sid, None) is not None:
            self.save()

    # Gün başı bakiyesi (UTC gün)
    def day_start(self, day: str, balance: float) -> float:
        d = self.data["day"]
        if d.get("date") != day:
            d.clear()
            d.update({"date": day, "balance": balance})
            self.save()
        return float(d["balance"])

    # cTrader token'ları (yenilenen token kalıcı olsun diye)
    @property
    def tokens(self) -> dict:
        return self.data["tokens"]

    def set_tokens(self, access: str, refresh: str) -> None:
        self.data["tokens"] = {"access": access, "refresh": refresh}
        self.save()

    # Canlı hesap onayı: yalnız kullanıcının onayladığı hesap numarasında işlem açılır
    @property
    def armed_login(self) -> int | None:
        v = self.data.get("armed_login")
        return int(v) if v is not None else None

    def set_armed(self, login: int | None) -> None:
        """login verilirse o hesap onaylanır; None verilirse yeni işlemler durdurulur."""
        self.data["armed_login"] = login
        self.data["paused"] = login is None
        self.save()

    @property
    def paused(self) -> bool:
        return bool(self.data.get("paused"))
