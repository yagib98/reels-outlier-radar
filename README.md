# v4.0 — Global Arbitraj + Trend & Outlier Radarı

Pazartesi, çarşamba ve cuma 09.00 Türkiye saatiyle planlanır. Actions yoğunluğu gecikmeye neden olabilir. Her turda Instagram’da çift, uzman ve TR havuzlarından ikişer etiket seçilir. Uzman havuzunda konuşmalı beslenme önerileri ile danışan ve meslek diyalogları eşleştirilir. Çift havuzu günlük hayat ve evlilik mizahına odaklanır. TikTok için bir global çift ve bir global uzman etiketi seçilir. Global etiketler erken keşif amaçlıdır. Coğrafyayı veya 2–4 haftalık öncülüğü kanıtlamaz.

## Yaklaşık 10 dakikada kurulum

1. **Apify hesabını hazırla.** [Ücretsiz planı](https://apify.com/pricing) seç. [Apify Console → Settings → Integrations](https://console.apify.com/settings/integrations) üzerinden bir API token oluştur. Değeri yalnızca GitHub Secrets'a gir. Uygulama tokenı Bearer başlığında iletir.
2. **İsteğe bağlı Telegram bildirimlerini aç.** Telegram'da [@BotFather](https://t.me/BotFather) sohbetine `/newbot` yaz, ad ve kullanıcı adı seç. Verilen tokenı sakla. Yeni botla özel sohbette Başlat'a basıp bir mesaj gönder. PowerShell'de aşağıdaki komutlarla son özel sohbet kimliğini al. Botu başkaları da kullanıyorsa kullanıcı adını kontrol et. Komut tokenı geçmişe yazmaz.

   ```powershell
   $bot = Read-Host "Bot token" -MaskInput
   try {
     $updates = Invoke-RestMethod "https://api.telegram.org/bot$bot/getUpdates" -ErrorAction Stop
     $updates.result.message.chat | Where-Object type -eq private | Select-Object -Last 1 id,username
   } catch { Write-Warning "Bot tokenını ve bağlantıyı kontrol et." }
   finally { Remove-Variable bot }
   ```

   PowerShell 7 kullan. Sonuç boşsa bota tekrar mesaj gönder. Başka bir webhook kullanan bot yerine bu proje için ayrı bot oluştur. İki Telegram değerinden biri boşsa bildirim atlanır.
3. **GitHub deposunu oluştur.** GitHub Free ile Pages için herkese açık bir depo kullan. Bu klasörün **içeriğini** depo köküne koy. `.github/workflows/radar.yml`, `docs/` ve `radar.py` kökte olmalı. Genel depoda referansların, kullanıcı adlarının, açıklamaların ve geçmiş kayıtların herkese açık olacağını unutma. Depoya gizli anahtar veya özel veri ekleme.
4. **Secrets ekle.** Depoda Settings → Secrets and variables → Actions → New repository secret üzerinden zorunlu `APIFY_TOKEN` ile isteğe bağlı `TG_BOT_TOKEN` ve `TG_CHAT_ID` değerlerini ayrı ayrı kaydet. Varsayılan dal kurallarının Actions botunun sonuçları yazmasına izin verdiğini doğrula.
5. **Paneli aç.** Settings → Pages → Build and deployment → Deploy from a branch altında varsayılan dalı ve `/docs` klasörünü seçip Save'e bas. İlk yayının tamamlanmasını bekle. [GitHub belgelerine göre](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) bot tokenıyla yapılan push otomatik Pages derlemesi başlatmaz. Bu yüzden iş akışı değişiklikten sonra [Pages build API'sini](https://docs.github.com/en/rest/pages/pages#request-a-github-pages-build) çağırır. Bunun için `pages: write` izni tanımlıdır.
6. **İlk test.** `seed_reels.json` boş kalsın. Actions → Outlier Reels Radar → Run workflow ile varsayılan dalı seçip çalıştır. Logda etiket, sonuç ve yeni video sayısını kontrol et. Eşleşme yoksa panel ve görülenler değişmez. Yeni referansların önbelleği yine kaydedilir. Panel ilk eşleşmeye kadar “Henüz uygun video yok” gösterir. Yenile yalnızca kaydedilen veriyi okur. Yalnız panel verisi değişince Pages derlemesi istenir. Pages kapalıysa veya istek başarısız olursa uyarı verilir ve tarama başarılı kalır. Pages kaynağını ve izinleri kontrol edip derlemeyi tekrar başlat.

## Gizli Depo + Vercel Alternatifi

1. Kişisel GitHub hesabında **Private** depo oluştur. Yukarıdaki Secrets adımını uygula ve Pages'i kapalı tut. [Hobby](https://vercel.com/docs/plans/hobby) kişisel, ticari olmayan kullanım içindir. Klinik veya işletme kullanımı için plan koşullarını kontrol et.
2. Vercel'e yalnızca boş başlangıç sürümünü aktar. İlk yayında `docs/data.json` mutlaka `[]` olsun. Root Directory olarak `docs`, Framework Preset olarak **Other** seç. İlk yayın herkese açık olabileceğinden gerçek taramadan önce Settings → Git üzerinden otomatik üretim yayınını önlemek için depoyu ayır.
3. Settings → Deployment Protection altında **Vercel Authentication → Standard Protection** seç. [Ücretsiz koruma](https://vercel.com/docs/deployment-protection) üretim alan adını kapsamaz. Gerçek veriyi yalnızca korumalı **Preview** adresinde tut. Üretime yükseltme ve herkese açık paylaşım bağlantısı oluşturma.
4. İlk tarama sonrasında güncel depoyu yerelde al. Proje kökünden [Vercel CLI](https://vercel.com/docs/cli/deploying-from-cli) ile `vercel link` üzerinden **mevcut** projeyi seç ve `vercel deploy` çalıştır. `--prod` kullanma. Gizli pencerede hem önizleme adresinin hem `/data.json` yolunun oturum istediğini doğrula. Sonraki güncellemelerde bu önizleme yayınını tekrarla. [Özel depolarda Git yazar kontrolü](https://vercel.com/docs/git#deploying-private-git-repositories) bot commit'lerinin otomatik yayınını engelleyebilir.

## Keşif ve filtreler

Ortak filtrelerden sonra aşağıdaki kategorilerden biri yeterlidir. Aynı video birden çok rozet alabilir.

| Havuz | Yaş | Trend (saatlik / toplam) | Viral | Outlier tabanı | Küçük hesap tabanı |
|---|---|---|---|---|---|
| Global Çift | 21 gün | 15.000 / 50.000 | 750.000 | 45.000 | 60.000 |
| Global Uzman | 21 gün | 4.000 / 20.000 | 200.000 | 20.000 | 30.000 |
| TR Trend | 14 gün | 4.000 / 20.000 | 200.000 | 20.000 | 25.000 |

- Trend en fazla 72 saattir. Hız, toplam izlenmenin en az iki saat kabul edilen yaşa bölümüdür. Anlık hız değişimini ölçmez.
- Outlier için aynı platform ve etikette en az üç geçerli tekil video, pozitif medyan ve en az 2,2 kat izlenme gerekir. Küçük hesap için mevcut kayıttaki takipçi sayısı 1.000–150.000 aralığında ve izlenme en az üç katı olmalıdır. Ek profil çağrısı yapılmaz.
- Fotoğraf, carousel, gelecekteki veya bozuk tarihler, bilinen süresi 7–90 saniye dışında kalanlar, açık reklam, çekiliş ve bariz spam elenir. Konu uyarlamasına izin verilir. AI bayrağı, animasyon ya da üretim aracı etiketleri ve hesap adı sinyalleri ayrı sayılır. AI, yapay zeka, ChatGPT ve Claude tek başına engellenmez. Görüntü analizi yapılmadığı için işaretsiz animasyonlar geçebilir.

### İçerik ve marka filtreleri

- **Yemek / Tarif elenen** sayacı tarif, malzeme, ölçü veya yemek hazırlığı sinyallerini ve yemek odaklı hesapları kapsar. Hesap adında dietitian, nutritionist veya diyetisyen de varsa tek başına hesap adı eleme nedeni olmaz. Protein, lunch, yemek ve beslenme sözcükleri tek başına engellenmez.
- **Marka uyumsuz / NSFW elenen** sayacı açıklama, başlık ve etiketlerdeki bel altı şaka ve müstehcen tıklama tuzaklarını kapsar. Bu metin kuralları görsel inceleme yapmaz. Birden fazla eşleşme varsa ilk eleme nedeni AI/animasyon, yemek metni, marka, yemek hesabı sırasıyla kaydedilir.
- Yeni taramalarda bu videolar medyana ve bildirimlere girmez. Eski panel kayıtları korunur. Telegram ve panel tarama anındaki yaşı 48 saatten itibaren gün, daha kısa sürelerde saat olarak bir ondalıkla gösterir.

## Kaynaklar ve 5 USD bütçe

[Instagram Scraper](https://apify.com/apify/instagram-scraper) 21 günlük pencereyle 6 × 15 sonuç ister. Etiket akışı kronolojik olmayabilir. [Clockworks TikTok Hashtag Scraper](https://apify.com/clockworks/tiktok-hashtag-scraper/input-schema) için 2 × 15 sonuç istenir. Ücretli video indirme seçeneği kapalıdır. GitHub Actions Variables üzerinden ENABLE_TIKTOK=false ile kapatılabilir. TIKTOK_ACTOR_ID aynı giriş ve çıkış şemasını kullanan bir aktörle değiştirilebilir. Erişim ve ücret modeli önce denetlenir. TikTok zaman aşımı, erişim veya fiyat hatası Instagram sonuçlarını durdurmaz.

[Apify API](https://docs.apify.com/api/openapi.json) hesap dönemi ve kullanımını kontrol eder. GitHub çalışması önce budget.json dosyasına son 31 gün için ihtiyatlı 35 sent rezervasyon yazar. 14 tur 4,90 USD ayırır. Aktör başına maxTotalChargeUsd üst sınırları Instagram 0,245 USD, TikTok 0,09 USD ve referanslar 0,01 USD. Rezervasyon gerçek ücret değildir, daha düşük ücretlerde bile 31 gün tutulur. Bakiye yetersizse tarama atlanır. Hesap doğrulaması veya rezervasyon push işlemi başarısız olursa aktör başlatılmaz. Başka projelerin tüketimini de Console üzerinden izle.

### Sensör hesapları

sensor_accounts.json başlangıçta [] içerir ve istek yapmaz. Örnek giriş `[{"username":"ornek","pool":"GLOBAL_EXPERT","platform":"instagram"}]`. Her turda sıradaki bir hesaptan en fazla beş video istenir. Platform instagram veya tiktok olabilir. Havuz GLOBAL_COUPLE, GLOBAL_EXPERT veya TR_TREND olur. Sensör açıkken 37 sent ayrılır ve ek aktör üst sınırı 0,015 USD olur. Sensörler etiket medyanı üretmez.

### Panelden tarama ve harcama takibi

**Tarama başlat** düğmesi GitHub'da önceden doldurulmuş herkese açık bir issue açma formuna götürür. Depo sahibi olarak başlığı değiştirmeden **Create issue** ile onayla. Yalnızca depo sahibinin açtığı yeni talep çalışır. Anahtar girme. İşlem sonunda talep otomatik kapanır. **Çalışmaları izle** düğmesinden sonucu kontrol et.

Panelde docs/costs.json, son 31 günün radar harcamalarını ve güvenlik amacıyla ayrılan tutarları ayrı gösterir. Yalnızca GitHub Actions üzerinden çalışan radarın maliyetleri kaydedilir. İlk ücret yuvarlanmıştır. Doğrulanamayan ücretler bekleyen olarak gösterilir ve sonradan Console üzerinden kontrol edilmelidir. Bütçe kuralı değişmez.

### Referanslar ve önbellek

Panelde **Referans video ekle → Referans listesini düzenle** yolunu kullan. Liste herkese açık olduğu için özel URL paylaşma. Eski bir video için yaş sınırı yoktur. Yeni önerilere standart yaş ve içerik filtreleri uygulanır. Benzerlik etiketlerle aranır, görsel analiz yapılmaz. Konsept etiketlerini biliyorsan örneğin `{"pool":"GLOBAL_COUPLE","tags":["couplepov","marriedlifehumor"]}` nesnesini listeye ekleyebilirsin. İsteğe bağlı url alanıyla birlikte de geçerlidir. Bu biçim referans kazıması yapmaz. TikTok fikirleri için de etiketleri yazabilirsin. Referans sinyalleri Instagram rotasyonunda kullanılır.


`seed_reels.json` içinde iki biçimi birlikte kullanabilirsin. Örnek kodları gerçek Reels kısa kodlarıyla değiştir.

```json
[
  "https://www.instagram.com/reel/KISA_KOD/",
  {"url": "https://www.instagram.com/reel/IKINCI_KOD/", "pool": "TR_TREND"},
  {"url": "https://www.instagram.com/reel/UCUNCU_KOD/", "pool": "GLOBAL_EXPERT"}
]
```

Düz bağlantıda yeni etiketlerin havuzu `GLOBAL_COUPLE` olur. Nesnede `GLOBAL_COUPLE`, `GLOBAL_EXPERT` veya `TR_TREND` kullan. Eski GLOBAL_LIFESTYLE girişleri GLOBAL_EXPERT olarak okunur. Bilinen etiketler `topics.json` havuzunu korur. Genel ve zaten seçili etiketler dışındaki en sık iki etiket aynı havuzdaki Instagram etiketlerinin yerini alır. Birden fazla havuzdan gelen yeni bir etikette en sık geçen havuz, eşitlikte listedeki ilk havuz seçilir.

`seed_cache.json` başlangıçta `{}` içerir. Geçerli bağlantılar paylaşım parametrelerinden arındırılır ve tekilleştirilir. Yalnızca önbellekte olmayanlar en fazla üçerli tek toplu referans isteğine girer. Başarılı sonuçların etiketleri ve havuzu depoya kaydedilir. Havuz değişikliği yeniden analiz gerektirmez. Başarısız veya eşleştirilemeyen kayıtlar sonraki taramada tekrar denenir. Listeden çıkardığın bağlantı sinyal üretmez ancak önbellekte kalır. Yeniden analiz için ilgili anahtarı sil. Boş veya geçersiz liste referans kredisi tüketmez. Etiket taraması her çalışmada devam eder. Havuzlar coğrafi konumu veya trendin Türkiye'ye geliş tarihini doğrulamaz.

### Teslimat

Platform başına filtre hunisi, no_items, AI/animasyon elemesi ve yeni rozet dağılımı loglanır. Telegram önce havuz başına iki yer ayırır, kalan yerleri puanla doldurur. En çok altı yeni video gönderilir. 48 MB sınırında, adres yoksa veya indirme başarısızsa bağlantıya döner. Panel 120 sonuç ve görülenler listesi 2.500 kimlik tutar. Marka kurallarını içeren prompt bir mevzuat uygunluk belgesi değildir.

### Videoyu Gemini ile kullanma

Telegram'da MP4 geldiyse videoyu cihazına kaydet. Mesajdaki **Prompt kartı** bağlantısı panelde ilgili videoyu açar. Panelden başladıysan **Videoyu al** bölümündeki kısa kodu Telegram grubunda ara. Tekli veya çift promptunu kopyala. Gemini'de erişim hakkın olan video dosyasını ekle ve promptu aynı mesajda gönder. Sadece bağlantı geldiyse Instagram'ın izin verdiği indirme seçeneğini kullan. Dosya olmadan görüntü analizi istenmez. GitHub'a MP4, geçici CDN adresi veya grup kimliği yazılmaz. Çekildi işareti tarayıcıda kalır.

Manuel çalıştırmada **Yalnızca test ve bütçe kontrolü** seçeneği gerçek hesap limitini okur. Tarama yapmaz, bütçe ayırmaz ve Telegram mesajı göndermez.

## Yerel doğrulama

Python 3.11 ile proje kökünde çalıştır.

```sh
python -m pip install -r requirements.txt
python -m py_compile radar.py
python -m json.tool seed_reels.json
python -m json.tool seed_cache.json
python -m json.tool topics.json
python -m json.tool sensor_accounts.json
python -m json.tool budget.json
python -m json.tool seen.json
python -m json.tool docs/data.json
python -m unittest -v
python -m http.server 8000 --bind 127.0.0.1 --directory docs
```

[Yerel paneli aç](http://127.0.0.1:8000/). Testler geçici dosyalar ve örnek API yanıtları kullanır. Gerçek tarama için ortam değişkenleri tanımlandıktan sonra `python radar.py` çalıştırılır. Bu komut kredi kullanır ve Telegram yapılandırılmışsa mesaj gönderir.
