# IMPERION X Pro: Pine göstergesi

| Dosya | Durum |
|---|---|
| `IMPERION_X_Pro34.pine` | Güncel. Varsayılan ayarlarla sinyalleri 3.3 ile aynıdır. |
| `IMPERION_X_Pro33.pine` | Önceki sürüm. 3.4 ile karşılaştırmak (aşama 0 taban çizgisi) için durur. |

## 3.4'te ne değişti

Hiçbiri varsayılan sinyali değiştirmez. Değiştirebilecek olanlar ayarla açılır ve
"Deney" diye işaretlidir.

### Aşama 1: kayıt doğruluğu
- **İki aşamalı giriş alarmı.** grup 9 → **Giriş fiyatı (muhasebe) = Sonraki mum açılışı** (varsayılan) iken:
  - Sinyal mumunun kapanışında `event:"entry"`, `stage:"provisional"` (seviyeler geçici).
  - Sonraki mumun ilk tikinde `event:"open"`, `stage:"final"`, aynı `id` ile kesin seviyeler.
  - Yeni koşul: **Giriş kesinleşti (sonraki açılış)**.
- **Kalıcı plan kimliği**: `sembol-periyot-sinyalMumuZamanı(sn)`. Grafik yeniden yüklense de değişmez.
- **Aynı mumda birden çok olay tek kayıt**: `hits:"tp1,tp2"`, `reached` (ulaşılan en yüksek hedef).
- **Boşluklu stop** (`gap_fill`) ve **aynı mumda stop ve hedef** (`ambiguous`) işaretlenir.
- **Delta kaynağı**: tek mum / 20 mum / profil için ayrı kod (`fp`, `sub`, `clv`, `none`).
- **Veri yoksa politikası** (grup 8 → *Veri yoksa*): `Geç (3.3)` varsayılan; `Engelle` deneydir.
  Kaç sinyalin veri yokken geçtiği raporda ve JSON'da (`delta_bypass`) yazar.
- **Elenen aday kaydı**: son adayın elenme nedeni ve aday dizisi (`cand_n`). Panoda satır 13–14.
- Skor etiketi düzeltildi: "Normalize (10 bileşen)" (5 × 15 + 5 × 5 = 100).

### Aşama 2: yalnız etiket (girişe etkisi yok)
- **Fitil reddi** (süpürme), **kırıp test etme** (kırılan pivotun geri testi), **çift olay**.
- **FVG takibi**: en çok 5 aktif boşluk; dolum %, ilk temas, kapanma nedeni
  (dolum / dönüş / süre / taşma), ilk temastan sonra 1R'den önce stop oranı.
- **Trend yaşı**: açık fazın süresi ve aynı yöndeki son 30 fazın medyanı.
- **Yönlü oynaklık** (`dvol`, −1…+1, 24 mum).
- Etiketler JSON'da `tags` alanında; performans raporunda "3.4 etiketleri" bölümünde.

### Aşama 3: çıkış deneyi
- **Model E • Uç takip 25/25/50**: D gibi kısmi kapanır; stop, kapanış yerine planın
  ulaştığı uç fiyattan `k × ATR` geride izler. Stop asla gevşemez.
- Karşılaştırma modelleri yeni plan gelince zorla kapanırsa sayılır (`zorla kapanan`).

### Rapor
- Performans tablosu bölümlere ayrıldı (grup 9 → **Rapor bölümü**: Tümü / Özet /
  Modeller ve skor / Kurulum ve rejim / 3.4 etiketleri). Telefonda tek bölüm seçin.
- Yeni grup **12 Kayıt ve etiketler (3.4)**.

## TradingView'e ekleme

1. Pine Düzenleyici → Yeni → kodun tamamını yapıştırın → **Kaydet** → **Grafiğe ekle**.
2. 3.3 göstergesini grafikte bırakabilirsiniz; ikisi aynı sinyali vermelidir.

## Aşama 0: taban çizgisi (bir kez, değişiklikten önce)

Her biri için 3.3 ve 3.4'ü aynı ayarlarla grafiğe ekleyin ve performans tablosunun
ekran görüntüsünü alın:

| Sembol | Periyot |
|---|---|
| `BINANCE:BTCUSDT` | 1 saat |
| `OANDA:XAUUSD` (ya da kullandığınız altın) | 1 saat |
| `CME_MINI:NQ1!` | 1 saat |

Kontrol: işlem sayısı, toplam R, düşüş ve kârlı oranı iki sürümde **aynı** olmalı.
Fark varsa 3.4'ü kullanmayın; ekran görüntülerini gönderin.

## Alarm (karşılaştırma için, güvenli yol)

Servis zaten aynı sembollerde kendi işlem yapar. TradingView alarmını **`/webhook`'a değil
`/paper`'a** gönderin: yalnız günlüğe yazılır, işlem açılmaz, Telegram'a gitmez.

- Koşul: `IMPERION X Pro 3.4` → **Any alert() function call**.
- Webhook URL: `https://<alan-adınız>/paper/<WEBHOOK_TOKEN>`.
- Ayar: grup 9 → **Alarm mesaj biçimi = JSON**.
- 30 plan tamamlanınca: `https://<alan-adınız>/audit/<WEBHOOK_TOKEN>`.
