# Araştırma araçları (aşama 3–4)

Hepsi sıfır maliyet, sabit 1R ve sabit puan eşiği (55) ile çalışır. Bir seferde **tek değişken** değişir.
Komutlar `signal_bot` klasöründen çalışır; ek paket gerekmez (yalnız Python 3.11+).

| Modül | Ne yapar |
|---|---|
| `data.py` | CSV (`t,o,h,l,c,v`, epoch sn UTC; `.gz` olabilir) ya da cTrader `get_trendbars` JSON okur. 1 saatlikten 4S / 1G / 1H (pazartesi) mumu toplar. |
| `backtest.py` | Motoru çalıştırır, işlemleri çıkarır; toplam R, düşüş, kâr faktörü, kayıp serisi, TP1 sonrası geri verilen. Etiket, trend yaşı, oynaklık ve kurulum kırılımları. `same_entries`: referans girişlerinde başka çıkış modeli (kilitsiz). |
| `stats.py` | Aya hizalı ileriye dönük dönemler (varsayılan 12 ay geliştirme / 3 ay sınama / 3 ay adım), haftalık eşli bootstrap. |
| `experiments.py` | Adayları (B, C, D, E, veri kalitesi engeli, veri yoksa engelle) referansla karşılaştırır ve rapor yazar. |
| `match_alerts.py` | Günlükteki (journal.jsonl) TradingView alarmlarını motor kayıtlarıyla eşleştirir, eksik / çift kayıt arar. |
| `parity.py` | TradingView grafik dışa aktarımındaki sinyalleri Python motoruyla mum mum karşılaştırır. |

## Deney

```bash
python -m research.experiments --out rapor.md
```

```bash
python -m research.experiments --data btc=btc_h1.csv --data xau=xau_h1.csv --dev 12 --test 3 --step 3 --out rapor.md
```

Karar kuralı (her aday için, aynı haftalar, aday − referans):

| Sonuç | Karar |
|---|---|
| Haftalık farkın %95 aralığı sıfırı içeriyor | **ERTELE**: varsayılan (3.3) kalır |
| Aralığın üstü sıfırın altında | **REDDET** |
| Düşüş (max drawdown) büyüyor | **REDDET** |
| Diğer | **KABUL ADAYI**: başka varlıkta ve canlı kâğıt planda doğrulanmadan varsayılan olmaz |

Son çalıştırma: [`RESULTS.md`](RESULTS.md) (depodaki örnek veri, BTC 1 saat, ≈ 6,5 ay). Hiçbir aday
3.3'ü geçmedi; hepsi ERTELE. Örnek veride 5 dk mumu yok; delta CLV tahminidir, bu yüzden "veri kalitesi engeli"
adayı hiç işlem açmaz. 12/3 dönemler için en az 15 aylık veri gerekir; örnek veriyle `--dev 3 --test 1 --step 1` kullanın.

## Alarm denetimi (30 plan)

TradingView 3.4 alarmı `/paper/<token>` adresine gönderilir; servis yalnız günlüğe yazar.
Motor kendi kayıtlarını aynı günlüğe yazar. Denetim:

- Canlı: `GET /audit/<token>` (ya da `?min_plans=30`).
- Yerel: `python -m research.match_alerts journal.jsonl --min 30`.

Kontroller: girişi olmayan kayıt, çift giriş / açılış / çıkış, aynı hedef iki kez, çıkıştan sonra olay,
geçici girişin açılış kaydı yok; TradingView ↔ motor: sembol, sinyal mumu zamanı ve yön.
Herhangi bir sorun → **DURDUR**; 30 tamamlanmış plandan az → **BEKLE**; temiz → **GEÇTİ**.

## Pine ↔ Python eşleşme

1. TradingView'de 3.4'ü ekleyin; grup 8 → **Delta kaynağı = Sadece tahmin (CLV)**.
2. Grafik → *Export chart data* (CSV).
3. `python -m research.parity export.csv --asset crypto --tick 0.01 --warmup 500`

Eşleşme oranı ve farklı mumların listesi yazılır. Fark beklenen yerler: üst periyot mum sınırı
(borsa saati) ve göstergenin geçmişinin başlangıcı (ısınma).

## Kayıtlı referans (altın kayıt)

`tests/fixtures/golden_33.json.gz`: 3.3 motorunun BTC / XAU / NAS × A–D olayları.
`tests/test_engine34.py` 3.4'ün bunu birebir ürettiğini denetler. Motor kuralı bilerek
değişirse: `python -m tests.golden` ile yeniden üretin ve nedenini commit mesajına yazın.
