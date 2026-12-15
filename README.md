# IMPERION CORE: IMPERION X Pro 3.3

IMPERION X Pro 3.3 sinyal motoru ve onunla cTrader'da kendi kendine işlem yapan Railway servisi.
Servis TradingView olmadan çalışır: mumları doğrudan cTrader'dan alır (BTC, altın, Nasdaq; 1 saatlik).

| Klasör | İçerik |
|---|---|
| [`pine/`](pine/) | `IMPERION_X_Pro33.pine`: TradingView göstergesi (Pine v6). Sinyal, stop ve hedefleri üretir; JSON alarm gönderir. |
| [`signal_bot/`](signal_bot/) | Railway servisi. Pro 3.3 motorunun Python sürümü cTrader mumlarıyla sinyal üretir; Telegram'a mesaj atar ve cTrader Open API ile emir açar, kısmi kapatır, stopu taşır. TradingView alarmı da (isteğe bağlı) kabul eder. |

```
cTrader canlı mumlar (H1 + M5/H4/D1/W1) ──▶ Railway servis (Pro 3.3 motoru) ──▶ Telegram
                                                   └──────▶ cTrader hesabı (emir aç / kapat)
```

Kurulum ve canlı hesap bağlantısı: [`signal_bot/README.md`](signal_bot/README.md).
