# IMPERION CORE: IMPERION X Pro 3.4

IMPERION X Pro sinyal motoru ve onunla cTrader'da kendi kendine işlem yapan Railway servisi.
Servis TradingView olmadan çalışır: mumları doğrudan cTrader'dan alır (BTC, altın, Nasdaq; 1 saatlik).

| Klasör | İçerik |
|---|---|
| [`pine/`](pine/) | TradingView göstergesi (Pine v6). `IMPERION_X_Pro34.pine` güncel sürüm; `IMPERION_X_Pro33.pine` karşılaştırma için durur. Değişiklikler ve kullanım: [`pine/README.md`](pine/README.md). |
| [`signal_bot/`](signal_bot/) | Railway servisi. Motorun Python sürümü cTrader mumlarıyla sinyal üretir; Telegram'a mesaj atar, cTrader Open API ile emir açar, kısmi kapatır, stopu taşır. Her olayı günlüğe yazar ve TradingView alarmlarıyla karşılaştırır (`/paper`, `/audit`). |
| [`signal_bot/research/`](signal_bot/research/) | Sıfır maliyetli araştırma araçları: geri test, ileriye dönük dönemler, bootstrap kararı, Pine↔Python eşleşme ve alarm denetimi. [`README`](signal_bot/research/README.md). |

```
cTrader canlı mumlar (H1 + M5/H4/D1/W1) ──▶ Railway servis (Pro 3.4 motoru) ──▶ Telegram
                                                   ├──────▶ cTrader hesabı (emir aç / kapat)
TradingView 3.4 JSON alarmı ──/paper──▶ günlük ────┴──────▶ /audit (eşleşme ve kayıt denetimi)
```

3.4, 3.3'ün sinyallerini değiştirmez (varsayılan ayarlarla aynı giriş, stop, hedef ve sonuç).
Eklenenler kayıt, ölçüm ve deney seçenekleridir; varsayılan dışı seçenekler ancak
araştırma kararı "KABUL ADAYI" verirse önerilir. Şu anki karar: hiçbiri 3.3'ü geçmedi.

Kurulum ve canlı hesap bağlantısı: [`signal_bot/README.md`](signal_bot/README.md).
