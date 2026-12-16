"""Pozisyon büyüklüğü ve risk kuralları (saf fonksiyonlar, test edilebilir)."""
from __future__ import annotations

import math
from dataclasses import dataclass


def round_price(x: float, digits: int) -> float:
    return round(x, max(0, digits))


def relative_points(distance: float, digits: int) -> int:
    """Fiyat mesafesini cTrader'ın 1/100000 birimine çevirir (sembolün basamağına yuvarlanır)."""
    d = round_price(abs(distance), digits)
    return int(round(d * 100000))


def volume_for_risk(risk_money: float, sl_distance: float, step_volume: int,
                    min_volume: int, max_volume: int) -> int:
    """Riske göre hacim (cTrader birimi: baz varlığın 1/100'ü).

    Zarar = adet × SL mesafesi (fiyat, kotasyon para birimi). Hacim aşağı yuvarlanır;
    en küçük hacim bile riski aşıyorsa 0 döner (işlem açılmaz, risk büyütülmez).
    """
    if risk_money <= 0 or sl_distance <= 0 or step_volume <= 0:
        return 0
    units = risk_money / sl_distance
    vol = int(math.floor(units * 100 / step_volume)) * step_volume
    if max_volume > 0:
        vol = min(vol, (max_volume // step_volume) * step_volume)
    if vol < max(min_volume, step_volume):
        return 0
    return vol


def partial_volume(initial: int, fraction: float, remaining: int, step: int, min_volume: int) -> int:
    """Kısmi kapanış hacmi; kalan pozisyon en küçük hacmin altına düşecekse 0 döner."""
    if fraction <= 0 or step <= 0:
        return 0
    vol = int(math.floor(initial * fraction / step)) * step
    if vol <= 0 or remaining - vol < max(min_volume, step):
        return 0
    return vol


# Modellere göre TP1 / TP2'de kapatılan pay (göstergedeki mF1 / mF2 ile aynı)
PARTIALS = {"A": (0.0, 0.0), "B": (0.0, 0.0), "C": (0.33, 0.33), "D": (0.25, 0.25), "E": (0.25, 0.25)}


@dataclass
class RiskCheck:
    ok: bool
    reason: str = ""


def check_new_trade(balance: float, day_start_balance: float, open_positions: int,
                    open_risk_money: float, new_risk_money: float, risk_pct: float,
                    daily_loss_pct: float, max_total_risk_pct: float, max_positions: int) -> RiskCheck:
    if balance <= 0:
        return RiskCheck(False, "bakiye okunamadı")
    if daily_loss_pct > 0 and day_start_balance > 0 and balance <= day_start_balance * (1 - daily_loss_pct / 100):
        return RiskCheck(False, f"günlük zarar sınırı (%{daily_loss_pct:g}) doldu")
    if max_positions > 0 and open_positions >= max_positions:
        return RiskCheck(False, f"en fazla {max_positions} açık pozisyon")
    if max_total_risk_pct > 0 and open_risk_money + new_risk_money > balance * max_total_risk_pct / 100 + 1e-9:
        return RiskCheck(False, f"toplam açık risk %{max_total_risk_pct:g} sınırını aşar")
    return RiskCheck(True)
