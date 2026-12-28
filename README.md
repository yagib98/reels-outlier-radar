# Outlier Reels Radarı

Hesap listesi gerekmez. Radar pazartesi, çarşamba ve cuma Türkiye saatiyle 09.00 için planlanır. GitHub yoğunluğa göre gecikebilir. Her çalışmada 3 global çift, 3 global uzman ve 2 Türkiye etiketi taranır. Üç planlı çalışmada 20 temel etiketin tamamı kapsanır.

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
6. **İlk test.** `seed_reels.json` boş kalsın. Actions → Outlier Reels Radar → Run workflow ile varsayılan dalı seçip çalıştır. Logda etiket, sonuç ve yeni outlier sayısını kontrol et. Eşleşme yoksa panel ve görülenler değişmez. Yeni referansların önbelleği yine kaydedilir. Panel ilk eşleşmeye kadar “İlk tarama bekleniyor” gösterir. Yenile yalnızca kaydedilen veriyi okur. Yalnız panel verisi değişince Pages derlemesi istenir. Pages kapalıysa veya istek başarısız olursa uyarı verilir ve tarama başarılı kalır. Pages kaynağını ve izinleri kontrol edip derlemeyi tekrar başlat.

## Gizli Depo + Vercel Alternatifi

1. Kişisel GitHub hesabında **Private** depo oluştur. Yukarıdaki Secrets adımını uygula ve Pages'i kapalı tut. [Hobby](https://vercel.com/docs/plans/hobby) kişisel, ticari olmayan kullanım içindir. Klinik veya işletme kullanımı için plan koşullarını kontrol et.
2. Vercel'e yalnızca boş başlangıç sürümünü aktar. İlk yayında `docs/data.json` mutlaka `[]` olsun. Root Directory olarak `docs`, Framework Preset olarak **Other** seç. İlk yayın herkese açık olabileceğinden gerçek taramadan önce Settings → Git üzerinden otomatik üretim yayınını önlemek için depoyu ayır.
3. Settings → Deployment Protection altında **Vercel Authentication → Standard Protection** seç. [Ücretsiz koruma](https://vercel.com/docs/deployment-protection) üretim alan adını kapsamaz. Gerçek veriyi yalnızca korumalı **Preview** adresinde tut. Üretime yükseltme ve herkese açık paylaşım bağlantısı oluşturma.
4. İlk tarama sonrasında güncel depoyu yerelde al. Proje kökünden [Vercel CLI](https://vercel.com/docs/cli/deploying-from-cli) ile `vercel link` üzerinden **mevcut** projeyi seç ve `vercel deploy` çalıştır. `--prod` kullanma. Gizli pencerede hem önizleme adresinin hem `/data.json` yolunun oturum istediğini doğrula. Sonraki güncellemelerde bu önizleme yayınını tekrarla. [Özel depolarda Git yazar kontrolü](https://vercel.com/docs/git#deploying-private-git-repositories) bot commit'lerinin otomatik yayınını engelleyebilir.

## Bütçe ve veri sınırları

Rotasyon aylık 5 ABD doları ücretsiz kredi hedefiyle tasarlandı. Etiket başına en fazla 20 sonuç istenir. Referanssız 13 taramada üst sınır 2.080 sonuçtur. Bu bir harcama garantisi değildir. [Aktör fiyatını ve kısıtlarını](https://apify.com/apify/instagram-hashtag-scraper/input-schema) ve Console kullanımını izle. Ücretsiz planda kal, otomatik ücretli yükseltme açma. Manuel çalıştırmalar ve referanslar ek kredi tüketir. Ücretsiz sonuçlar ilk sayfayla sınırlı olabilir ve Apify etiket üzerinden Reels sonuçlarının güvenilirliğine ilişkin uyarı veriyor.

### Referanslar ve önbellek

`seed_reels.json` içinde iki biçimi birlikte kullanabilirsin. Örnek kodları gerçek Reels kısa kodlarıyla değiştir.

```json
[
  "https://www.instagram.com/reel/KISA_KOD/",
  {"url": "https://www.instagram.com/reel/IKINCI_KOD/", "pool": "TR_TREND"},
  {"url": "https://www.instagram.com/reel/UCUNCU_KOD/", "pool": "GLOBAL_EXPERT"}
]
```

Düz bağlantıda yeni etiketlerin havuzu `GLOBAL_COUPLE` olur. Nesnede `GLOBAL_COUPLE`, `GLOBAL_EXPERT` veya `TR_TREND` kullan. Sonuncusu paneldeki `TR` havuzuna ve 20.000 izlenme eşiğine karşılık gelir. Bilinen etiketler `topics.json` havuzunu korur. Genel ve zaten seçili etiketler dışındaki en sık iki etiket eklenir. Birden fazla havuzdan gelen yeni bir etikette en sık geçen havuz, eşitlikte listedeki ilk havuz seçilir.

`seed_cache.json` başlangıçta `{}` içerir. Geçerli bağlantılar paylaşım parametrelerinden arındırılır ve tekilleştirilir. Yalnızca önbellekte olmayanlar tek toplu referans isteğine girer. Başarılı sonuçların etiketleri ve havuzu depoya kaydedilir. Havuz değişikliği yeniden analiz gerektirmez. Başarısız veya eşleştirilemeyen kayıtlar sonraki taramada tekrar denenir. Listeden çıkardığın bağlantı sinyal üretmez ancak önbellekte kalır. Yeniden analiz için ilgili anahtarı sil. Boş veya geçersiz liste referans kredisi tüketmez. Etiket taraması her çalışmada devam eder. Havuzlar coğrafi konumu veya trendin Türkiye'ye geliş tarihini doğrulamaz.

### Filtre Hunisi Özeti

Actions → Reels tara adımında her satır geçen ve elenen kayıt sayısını gösterir. Ham sayı hatalı yanıt satırlarını da içerir. Fotoğraf ve carousel kayıtları, eşleşmeyen kimlikler ve etiket içindeki tekrarlar ayrılır. Medyan, yaş ve izlenme filtrelerinden önceki tekil videolardan hesaplanır. Son aşamada görülenler ve farklı etiketlerdeki tekrarlar ayıklanır. Sonuç sıfırsa en fazla kayıp olan ilk aşama raporlanır. Eşikler otomatik değişmez.

Her etikette en az üç ayrı video ve sıfırdan büyük medyan gerekir. Son 7 günde yayımlanmış, süresi biliniyorsa 12–65 saniyelik, en az 2,2x medyan ve TR için 20.000, global için 45.000 izlenmeye ulaşmış videolar seçilir. Günlük izlenme hesabında en düşük yaş 6 saattir. Takipçisi 150.000'in altındaki hesaplar sıralamada %25 avantaj alır. Panel son 120 sonucu tutar. Görülen son 2.500 kimlik yeniden bildirilmez. Telegram en fazla altı sonuç gönderir. Video alınamazsa bağlantıya döner. Mesaj da gönderilemezse kayıt panelde kalır ve otomatik tekrar gönderilmez.

Panelden havuz ve etiket seç. Tekli veya çift promptunu kopyalayıp Gemini'ye yapıştır. Gemini videoyu açamazsa erişim hakkın olan dosyayı ekle. Ücretli LLM çağrısı yapılmaz. Çekildi işareti yalnızca o tarayıcıda saklanır.

## Yerel doğrulama

Python 3.11 ile proje kökünde çalıştır.

```sh
python -m pip install -r requirements.txt
python -m py_compile radar.py
python -m json.tool seed_reels.json
python -m json.tool seed_cache.json
python -m json.tool topics.json
python -m json.tool seen.json
python -m json.tool docs/data.json
python -m unittest -v
python -m http.server 8000 --bind 127.0.0.1 --directory docs
```

[Yerel paneli aç](http://127.0.0.1:8000/). Testler geçici dosyalar ve örnek API yanıtları kullanır. Gerçek tarama için ortam değişkenleri tanımlandıktan sonra `python radar.py` çalıştırılır. Bu komut kredi kullanır ve Telegram yapılandırılmışsa mesaj gönderir.
