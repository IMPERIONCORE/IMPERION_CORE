# IMPERION X Pro 3.4: Telegram + cTrader sinyal servisi

Railway üzerinde çalışan küçük bir web servisi. **TradingView gerekmez.**

1. **Motor** (`app/engine/`): IMPERION X Pro 3.4'ün sinyal motorunun Python sürümü
   (varsayılan ayarlarla sinyalleri 3.3 ile birebir aynı; `tests/test_engine34.py` denetler).
   Her saat başı cTrader'dan son mumları alır (1 saatlik grafik; 5 dk delta, 4S/1G/1H trend oyları)
   ve kapanan mumda gösterge ne yapacaksa onu üretir: giriş, TP1, TP2, kapanış.
   Varsayılan semboller: `BITCOIN`, `XAUUSD`, `#USNDAQ100` (FxPro adları).
2. **Telegram'a** sinyal, TP ve kapanış mesajı gönderir.
3. `EXECUTE=true` ise **cTrader** hesabında planı uygular:
   - Piyasa emri, SL ve TP3 ile açılır.
   - TP1/TP2'de model kadar kısmi kapanış yapılır ve stop taşınır.
   - Plan bitince kalan kapatılır.

```
cTrader mumları ──▶ Motor (Pro 3.4, Python) ──▶ Telegram
                          └──────▶ cTrader Open API (TLS 5035): emir aç / kısmi kapat / kapat
TradingView JSON alarmı (isteğe bağlı) ──webhook──┘
TradingView 3.4 alarmı ──/paper──▶ günlük (journal.jsonl) ──▶ /audit: TV ↔ motor eşleşmesi
```

Motor ile gösterge aynı kuralları uygular ama birebir aynı sinyali vermeyebilir:
- Veri cTrader'ın (FxPro) fiyatı ve **tick hacmi**dir; TradingView'deki borsa hacmi değildir.
- Delta, 5 dakikalık mumların yönü × tick hacmiyle hesaplanır (veri sınıfı B/C). Footprint yok.
- Günlük/haftalık mum sınırları aracı kurumun sunucu saatine göredir.
Pine kodu: [`../pine/IMPERION_X_Pro34.pine`](../pine/IMPERION_X_Pro34.pine) (değişiklikler: [`../pine/README.md`](../pine/README.md)).

## Güvenlik kuralları

- Kod varsayılanı güvenlidir; Railway ayarları ile değiştirilir:
  - `EXECUTE=false` iken hiç emir gönderilmez, yalnız Telegram mesajı gider.
  - `CTRADER_ENV=demo` iken canlı hesaplar reddedilir.
- **Canlı hesap** için üç şart birlikte gerekir:
  1. `CTRADER_ENV=live` ve `CTRADER_ALLOW_LIVE=true`.
  2. `CTRADER_ACCOUNT_ID`: canlı hesap numarası. Canlıda hesap kendiliğinden seçilmez.
  3. **Onay.** Servis canlı hesaba bağlanınca Telegram'a hesap numarası ve bakiyeyi yazar.
     `/ctrader/arm/<WEBHOOK_TOKEN>` adresi açılana kadar hiçbir işlem açmaz.
- **Acil durdurma:** `/ctrader/disarm/<WEBHOOK_TOKEN>`.
  - Yeni işlem açılmaz; açık pozisyonlar yerinde kalır.
  - Yeniden başlatmak için `/ctrader/arm/<WEBHOOK_TOKEN>`.
- Emirlerin hepsi `ORDER_LABEL` (IMPERION) etiketiyle açılır.
  - Servis yalnız bu etiketli pozisyonlara dokunur.
  - Elle açtığınız işlemlere dokunmaz.
- Risk sınırları her yeni işlemden önce kontrol edilir. Biri aşılırsa işlem açılmaz ve
  Telegram'a nedeni yazılır.
  - İşlem başına risk %1.
  - Günlük zarar %2.
  - Açık toplam risk %3.
  - En fazla 3 pozisyon.
- Lot her zaman aşağı yuvarlanır. Asgari lot riski aşıyorsa işlem atlanır, büyütülmez.
- Webhook adresindeki gizli token yanlışsa 404 döner. `/health` hesap bilgisi göstermez.
- Gizli değerler (token, secret) yalnız Railway Variables'ta durur. Depoya yazılmaz.

## 1) Telegram botu

1. Telegram'da **@BotFather** → `/newbot` → bota ad verin → verilen **token**'ı saklayın.
2. Botla bir sohbet açıp `/start` yazın.
   - Kanal kullanacaksanız botu kanala yönetici olarak ekleyin.
3. Sohbet id'sini bulmak için tarayıcıda `https://api.telegram.org/bot<TOKEN>/getUpdates`
   adresini açın. `"chat":{"id": ...}` değeri `TELEGRAM_CHAT_ID`'dir.
   - Kanal id'leri `-100…` ile başlar.

## 2) Railway

1. Railway → **New Project → Deploy from GitHub repo** → `IMPERION_CORE`.
2. Servis **Settings** ayarları:
   - **Root Directory** = `signal_bot`.
   - Branch istediğiniz dal (ör. `main`, birleştirdikten sonra).
   - Builder Dockerfile; `railway.json` bunu kendisi ayarlar.
3. **Volume ekleyin**, mount path `/data`.
   - Token'lar, açık plan kayıtları ve tekrar koruması burada saklanır.
   - Volume olmazsa her yeniden başlatmada bunlar kaybolur.
4. **Settings → Networking → Generate Domain**. Çıkan adresi `PUBLIC_URL` olarak yazın.
5. **Variables** (asgari):

| Değişken | Değer |
|---|---|
| `WEBHOOK_TOKEN` | en az 16 karakterlik rastgele metin (ör. bir parola üreticisinden 32 karakter) |
| `TELEGRAM_BOT_TOKEN` | BotFather token'ı |
| `TELEGRAM_CHAT_ID` | sohbet id'si |
| `PUBLIC_URL` | `https://<alan-adınız>` |

   Diğerleri için `.env.example` dosyasına bakın.

6. Deploy bitince `https://<alan-adınız>/health` adresi `{"status":"ok",…}` dönmeli.
   Telegram'a "servis çalışıyor" mesajı gelir.

## 3) Motor (TradingView'siz) ayarları

Varsayılanlar hazırdır; değiştirmek isterseniz Railway → Variables:

| Değişken | Varsayılan | Anlamı |
|---|---|---|
| `ENGINE` | `true` | Motoru açar. cTrader bağlantısı (bölüm 4) gerekir. |
| `ENGINE_SYMBOLS` | `BITCOIN:crypto,XAUUSD:other,#USNDAQ100:nas` | cTrader sembol adı ve seans kuralı (`crypto` UTC 07–17, `nas` New York 09–16, `other` Londra 07–12 / New York 08–17). |
| `EXIT_MODEL` | `A` | Çıkış modeli (A/B/C/D/E), göstergedeki gibi. E deneydir (araştırma kararı: ERTELE). |
| `SESSION_FILTER` | `true` | Seans dışında yeni sinyal yok. |
| `ENGINE_WINDOW` | `2000` | Her saat baştan hesaplanan 1 saatlik mum sayısı. |

- Motor mum kapandıktan birkaç saniye sonra çalışır. Kapanıştan 15 dakikadan eski sinyal
  (ör. servis yeniden başladıysa) işleme alınmaz.
- `/status` her sembolün son durumunu gösterir (yön, rejim, skor, açık plan).
- **Aynı sembol için TradingView alarmını da kurmayın**: iki kaynak aynı işlemi iki kez açar.

## 3b) TradingView alarmı (isteğe bağlı)

1. Grafikte **IMPERION X Pro 3.4** → Ayarlar → *9 Performans, maliyet ve ölçüm (Pro)* grubu.
   - **Alarm mesaj biçimi = JSON**.
   - Gösterge giriş, açılış (kesin seviyeler), TP1, TP2 ve plan kapanışı için ayrı JSON mesajı gönderir.
   - Aynı gruptaki **Grafikteki planın çıkış modeli** (A–E), cTrader'daki kısmi kapanışı da belirler.
2. **Alarm oluştur**:
   - Koşul: `IMPERION X Pro` (gösterge adı) → **Any alert() function call** (Herhangi bir alert() çağrısı).
   - Süre: açık uçlu.
   - **Bildirimler → Webhook URL**: `https://<alan-adınız>/webhook/<WEBHOOK_TOKEN>`.
   - Mesaj kutusunu boş bırakın. Gösterge mesajı kendisi doldurur.
3. Her sembol/zaman dilimi için ayrı alarm kurun (ör. BTCUSDT 1s, XAUUSD 1s).
   - Alarm kurulduğu andaki gösterge ayarlarını kullanır.
   - Ayar değiştirirseniz alarmı silip yeniden kurun.

## 4) cTrader bağlantısı (otomatik işlem)

1. <https://openapi.ctrader.com> → cTrader ID ile giriş → **Applications → Add new app**.
2. **Redirect URI**: `https://<alan-adınız>/ctrader/callback`.
3. Uygulama onaylanınca **Client ID** ve **Secret** değerlerini Railway'e girin:
   - `CTRADER_CLIENT_ID`
   - `CTRADER_CLIENT_SECRET`
4. Tarayıcıda `https://<alan-adınız>/ctrader/login/<WEBHOOK_TOKEN>` adresini açın.
   - cTrader'da hesaba izin verin.
   - "yetki kaydedildi" sayfası görünür; Telegram'a bildirim gelir.
   - Token'lar `/data`'da saklanır ve süresi dolunca kendiliğinden yenilenir.
5. Canlı hesap için Railway Variables:
   - `EXECUTE=true`
   - `CTRADER_ENV=live`
   - `CTRADER_ALLOW_LIVE=true`
   - `CTRADER_ACCOUNT_ID=<canlı hesap numarası>`

   Servis bağlanınca Telegram'a "CANLI cTrader hesabı bağlandı" mesajı gelir.
   Hesap numarası ve bakiye doğruysa `https://<alan-adınız>/ctrader/arm/<WEBHOOK_TOKEN>`
   adresini açın. Bu andan sonra her sinyalde işlem açılır.
6. Durum: `https://<alan-adınız>/status/<WEBHOOK_TOKEN>`.
   Acil durdurma: `https://<alan-adınız>/ctrader/disarm/<WEBHOOK_TOKEN>`.

### Sembol eşleme

TradingView'deki sembol (borsa öneki olmadan) cTrader'daki sembol adına çevrilir. Varsayılanlar:

| TradingView | cTrader |
|---|---|
| `BTCUSDT`, `BTCUSDT.P`, `BTCUSD` | `BITCOIN` |
| `XAUUSD`, `GOLD` | `XAUUSD` |

Başka sembol için `SYMBOL_MAP={"ETHUSDT":"ETHEREUM"}` ekleyin. Eşlemesi olmayan sinyal
yine Telegram'a gider ama işlem açılmaz.

### Fiyat farkı nasıl çözülür

TradingView fiyatı (ör. Binance BTCUSDT) broker fiyatından farklı olabilir. Bu yüzden:

- SL ve TP3 **mesafe olarak** (giriş fiyatına göre) gönderilir.
- Dolum fiyatı ile göstergenin giriş fiyatı arasındaki fark kaydedilir.
- TP1/TP2 sonrası taşınan stop bu farkla kaydırılır.
- Stop yalnız **iyileşen** yönde taşınır, asla geri açılmaz.

### Model → kısmi kapanış

| Gösterge modeli | TP1 | TP2 | Kalan |
|---|---|---|---|
| A, B | kapanış yok | kapanış yok | TP3 / plan çıkışı |
| C | %33 | %33 | %34 |
| D, E | %25 | %25 | %50 |

### Alarm olayları (JSON `event`)

| Olay | Ne zaman | Not |
|---|---|---|
| `entry` | Sinyal mumu kapanışı | `stage:"provisional"`: seviyeler sonraki açılışa göre kayacak. 3.3 alarmında `stage` yoktur. |
| `open` | Sonraki mumun ilk tiki | `stage:"final"`, aynı `id`, kesin giriş / stop / hedefler. Servis Telegram'a not düşer; işlem `entry` ile açılmıştır. |
| `tp1`, `tp2` | Hedef | Aynı mumda birden çok hedef tek kayıttır: `hits:"tp1,tp2"`. |
| `exit` | Plan biter | `reason`, `hits`, `gap_fill` (açılış stopun ötesinde), `ambiguous` (aynı mumda stop ve hedef). |

3.4 ek alanları: `plan_time`, `seq`, `src_bar` / `src_20` / `src_prof` (`fp`, `sub`, `clv`, `none`),
`delta_bypass`, `tags` (`wick`, `retest`, `double`, `fvg_touch`), `trend_age`, `trend_med`, `dvol`, `cand_n`.

## Uç noktalar

| Yol | Açıklama |
|---|---|
| `GET /health` | sağlık kontrolü (gizli bilgi yok) |
| `POST /webhook/<token>` | TradingView alarmı (işlem açabilir) |
| `POST /paper/<token>` | TradingView alarmı, **yalnız günlüğe**: işlem yok, Telegram yok |
| `GET /audit/<token>?min_plans=30` | günlük denetimi: eksik / çift kayıt, TV ↔ motor eşleşmesi; DURDUR / BEKLE / GEÇTİ |
| `GET /status/<token>` | açık planlar, günlük durum, son sonuç |
| `GET /ctrader/login/<token>` | cTrader yetkilendirme (10 dk pencere) |
| `GET /ctrader/arm/<token>` | bağlı hesabı onayla, işlemleri başlat |
| `GET /ctrader/disarm/<token>` | acil durdurma: yeni işlem açılmaz |
| `GET /ctrader/callback` | OAuth dönüşü |

Elle deneme (Telegram'a "test" mesajı düşer, işlem açılmaz):

```bash
curl -X POST "https://<alan-adınız>/webhook/<WEBHOOK_TOKEN>" -d '{"id":"t","event":"test","symbol":"BINANCE:BTCUSDT","dir":"LONG"}'
```

## Yerelde test

```bash
cd signal_bot && pip install -r requirements.txt pytest pytest-asyncio && pytest
```

## Günlük ve denetim

- Servis işlediği her olayı `DATA_DIR/journal.jsonl` dosyasına yazar (kaynak: `engine`, `tv`, `paper`).
  8 MB'ı geçince eski yarısı silinir.
- Karşılaştırma için TradingView alarmını `/paper/<token>`'a kurun (aynı sembolde `/webhook` çift işlem açar).
- 30 tamamlanmış planı bekleyin, sonra `/audit/<token>`:
  - **DURDUR**: kayıt sorunu ya da eşleşmeyen sinyal var; ayrıntı raporda.
  - **BEKLE (n/30)**: henüz yeterli plan yok.
  - **GEÇTİ**: kayıtlar temiz.
- Yerel denetim ve deneyler: [`research/README.md`](research/README.md).

## Notlar ve sınırlar

- Railway'de **tek replika** çalıştırın (`railway.json` öyle ayarlı). İki kopya aynı
  sinyali iki kez işleyebilir.
- Motor, cTrader geçmiş veri isteklerini 30 günlük (5 dk için 7 günlük) parçalarla yapar.
  İlk açılışta veri yüklemesi birkaç dakika sürebilir; sonra yalnız yeni mumlar çekilir.
- TradingView webhook'u bazen birkaç saniye gecikebilir.
  - Emir, sinyal mumu kapandıktan sonra piyasa fiyatından açılır.
  - Kayma olabilir.
- Gösterge sonuçları geçmiş veriye göre ayarlandı (örneklem içi). Canlı sonuç farklı olabilir.
- cTrader Open API protobuf dosyaları Spotware'in MIT lisanslı `OpenApiPy` paketinden
  alınmıştır (`app/ctrader/messages/LICENSE-spotware-OpenApiPy`).
