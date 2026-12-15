# IMPERION CORE: IMPERION X Pro 3.3

TradingView göstergesi ve onun sinyalleriyle cTrader'da işlem yapan Railway servisi.

| Klasör | İçerik |
|---|---|
| [`pine/`](pine/) | `IMPERION_X_Pro33.pine`: TradingView göstergesi (Pine v6). Sinyal, stop ve hedefleri üretir; JSON alarm gönderir. |
| [`signal_bot/`](signal_bot/) | Railway servisi. Alarmları alır; Telegram'a mesaj atar ve cTrader Open API ile emir açar, kısmi kapatır, stopu taşır. |

```
TradingView (canlı veri, Pro 3.3) ──webhook──▶ Railway servis ──▶ Telegram
                                                     └──────▶ cTrader hesabı (emir)
```

Kurulum ve canlı hesap bağlantısı: [`signal_bot/README.md`](signal_bot/README.md).
