from app.risk import check_new_trade, partial_volume, relative_points, volume_for_risk


def test_volume_btc_one_percent():
    # Bakiye 10 000 $, risk %1 = 100 $, SL 600 $ -> 0,1666 BTC -> adım 1 (0,01 BTC) ile 0,16 BTC = hacim 16
    assert volume_for_risk(100, 600, step_volume=1, min_volume=1, max_volume=100000) == 16


def test_volume_rounds_down_never_oversizes():
    vol = volume_for_risk(100, 600, step_volume=10, min_volume=10, max_volume=100000)
    assert vol == 10 and vol / 100 * 600 <= 100


def test_volume_zero_when_min_exceeds_risk():
    assert volume_for_risk(5, 600, step_volume=1, min_volume=1, max_volume=1000) == 0


def test_relative_points():
    assert relative_points(600.0, 2) == 60_000_000
    assert relative_points(1.23456, 2) == 123_000


def test_partial_volume_keeps_minimum():
    assert partial_volume(100, 0.33, 100, 1, 1) == 33
    assert partial_volume(3, 0.33, 3, 1, 1) == 0  # 0.99 -> 0
    assert partial_volume(4, 0.25, 1, 1, 1) == 0  # kalan en küçük hacmin altına düşerdi


def test_checks():
    ok = check_new_trade(10000, 10000, 0, 0, 100, 1, 2, 3, 3)
    assert ok.ok
    assert not check_new_trade(9790, 10000, 0, 0, 100, 1, 2, 3, 3).ok  # günlük %2
    assert not check_new_trade(10000, 10000, 3, 0, 100, 1, 2, 3, 3).ok  # pozisyon sayısı
    assert not check_new_trade(10000, 10000, 2, 250, 100, 1, 2, 3, 3).ok  # toplam risk %3
