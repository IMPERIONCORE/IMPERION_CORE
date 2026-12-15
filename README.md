# IMPERION CORE — BTC v8 analiz motoru

Analiz kuralları E8 hafızasında (btc-protokol). Bu depo hesap dosyalarını tutar.

- `btc8.py` — 8 katmanlı analiz hesabı. Veriler Claude oturumunda kullanıcının bağlantılarından (Binance spot+vadeli, OKX, Coinbase, Gemini, Hyperliquid/Coinversa, Nansen, CoinMarketCap, CoinGecko, FMP, Alpha Vantage, Twelve Data, E8) çekilir; dosya bunları oturum kaydından okuyup hesaplar. Opsiyon katmanı OKX'ten.
- `backtest.py` — kurulumların Binance vadeli 15m verisiyle geriye dönük testi.
- `sinyaller.csv` — her analizin puanı, kararı ve planı (kalibrasyon için).

İşlem açmaz. Yeni pozisyon yalnız kullanıcının "aç" komutuyla.

## IMPERION X Pro 3.3 sinyal servisi

- `pine/IMPERION_X_Pro33.pine`: TradingView göstergesi (Pine v6).
- `signal_bot/`: Railway'de çalışan servis.
  - Göstergenin JSON alarmlarını alır ve Telegram'a sinyal, TP ve kapanış mesajı gönderir.
  - cTrader emir iletimi varsayılan olarak kapalıdır (`EXECUTE=false`). Ancak kullanıcı açarsa çalışır; yalnız demo hesapta ve risk sınırlarıyla.
  - Kurulum: [`signal_bot/README.md`](signal_bot/README.md).
