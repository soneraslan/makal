# Akademik Yazım Uygulaması — İnceleme ve Yol Haritası

İnceleme tarihi: 18 Eylül 2026. Çalışma dizini: `H:\makal`.

## İlerleme kaydı

Son kontrol: 22 Eylül 2026.

| Yol haritası maddesi | Durum | Kanıt / sonraki adım |
|---|---|---|
| Kaynak silmenin üretimden ayrılması | ✅ Tamamlandı | `backend/api/routes.py` üretim sonunda yalnızca kütüphane koruma durumunu döndürüyor. Regresyon testi korunacak. |
| Taslak kaydı, geri yükleme ve proje geçişi | ✅ Tamamlandı | `frontend/draft-store.js` ve `/api/projects/{project_id}/draft` akışı; yenileme/geçiş testleri sürdürülecek. |
| Orchestrator semaphore sınırı | ✅ Tamamlandı | Semaphore `run_section` ve model çağrısını kapsıyor. Donanım ölçümü yapılacak. |
| Model hatalarının açık hata olarak dönmesi | ✅ Tamamlandı | `ModelUnavailableError`; hata metni akademik çıktı gibi kullanılmıyor. |
| Temiz ve yeniden üretilebilir Python ortamı | ✅ Tamamlandı | `.venv` Python 3.11.9, `requirements-dev.txt`, `pytest 8.3.5`; 22 Eylül kontrolünde `python -m pytest tests` ile 133 test geçti, frontend handler (62) ve frontend–API rota sözleşmesi denetimleri temiz. |
| Orchestrator paylaşılan çalışma durumu | ✅ Tamamlandı | Her makale üretimi yeni orchestrator, kalıcı `run_id`, iptal ve yeniden başlatma kurtarma kaydıyla çalışıyor. Vektör deposunda uygulama çapı etkin proje tutulmuyor; tüm route'lar proje kimliğini açıkça çözüyor. |
| Proje yedekleme ve geri yükleme | ✅ İlk dilim | Kasa; taslak, sürümler, kaynaklar, kasa notları, referanslar, çalışma kayıtları, dışa aktarımlar ve vektör verisiyle manifestli ZIP olarak yedeklenir. Arayüzden indirilebilir veya yeni kasa kimliğiyle geri yüklenebilir. Geri yükleme SHA-256 bütünlüğünü ve güvenli arşiv yollarını doğrular; mevcut kasanın üstüne yazma açık `overwrite` olmadan reddedilir. |
| Kanıt zinciri ve PDF sayfa bağlantısı | ✅ İlk dilim | Kaynaklı sohbet, citekey/sayfa konumu ve özgün kaynak dosyasını açma bağlantısı hazır. Kalite raporu, her citekey’li iddia için seçilen alıntıyı, sayfayı ve kaynak açma bağlantısını gösterir; kullanıcı isterse bu alıntılar üzerinde sınırlı model destekli anlamsal inceleme de çalışır. |
| Atıf doğrulamasının kapsamı | ✅ İlk genişletme | Citekey’li cümleler iddia metniyle ilgili vektör parçalarında aranır; en iyi adayın alıntı/sayfa konumu rapora taşınır. Sözcük örtüşmesi `supported/uncertain`; tekil aynı birimli sayısal uyuşmazlıklar ve açık olumsuzlama farkları `contradicted` olarak işaretlenir. İsteğe bağlı anlamsal inceleme, yalnızca bu alıntılara bakarak `supported/contradicted/uncertain` şemasını üretir; kanıt yoksa, model erişilemezse veya yanıt geçersizse `uncertain` kalır. İnsan etiketli bir iddia seti sağlandığında yerel kalibrasyon aracı doğruluk, karar sınıfı başına precision/recall/F1 ve karışıklık matrisi üretir. Bu bilimsel doğruluk veya tam anlamsal çıkarım kanıtı değildir. |
| Benzer ürün yaklaşımı: kaynak → kanıt → yazı | ✅ İlerliyor | Kanıt parçasından citekey/sayfa atfı ve özgün kaynak dosyasını açma bağlantısı var; kaynaklı sohbet soruları ve yanıtları oturum içinde görünür. Kalan: kalıcı çalıştırma geçmişi. |
| Referansların tam metin hafızası | ✅ Tamamlandı | Yeni yüklemelerde kasa notu yanında özgün PDF/DOCX/TXT/MD metninin tamamı sayfa/parça metadata’sıyla vektörleniyor; yeniden indeksleme de özgün dosyayı kullanıyor. |
| Kalıcı çalıştırma geçmişi | ✅ Tamamlandı | Makale üretimleri proje başına `reviews/runs.json` içinde `run_id`, durum, model/sağlayıcı ve tamamlanan bölümlerle tutuluyor; arayüzde izleniyor, iptal ediliyor ve yeniden başlatmada yarım işler `interrupted` durumuna taşınıyor. |
| Yerel ajan çıktı sözleşmesi | ✅ İlk genişletme | Bölüm ajanlarında dil ve tam bölüm/kelime-paragraf hedefleri sistem seviyesinde güçlendirildi; kısa yanıtlar tek tutarlı kullanıcı mesajıyla yeniden genişletiliyor ve regresyon testi var. Her çalıştırma ayrıca rolün beklediği girdi/çıktıyı, izinli citekey kapsamını ve kapsam dışı atıfları `agent_contracts` içinde raporlar; kuyruk yalnızca açıkça yeniden denenebilir model hatalarını tekrar dener. |
| Model çalışma politikası | ✅ İlk dilim | `local/hybrid/cloud` seçimi arayüzde görünür; backend `ModelManager` her çağrıda politikayı zorunlu uygular. Yerel mod, Ollama ile loopback adresindeki LM Studio dışındaki sağlayıcıları engeller. |
| Yerel/karma ajan politikası ve kuyruk | ✅ İlk dilim | Yerel/karma/bulut politika seçimi, kalıcı kuyruk, iptal ve yeniden başlatma kurtarması hazır. LM Studio'nun anahtarsız OpenAI-uyumlu yerel sunucusu ayarlanabilir ve model listesi alınabilir. Geçici model/bağlantı hatalarında yalnızca başarısız bölümler bir kez yeniden denenir; yapılandırma/politika hataları yeniden denenmez. |
| Literatür matrisi ajanı | ✅ İlk dilim | Proje kaynaklarından citekey, kasa özeti, özgün not bağlantısı ve seçili kanıt sayfasıyla düzenlenebilir Markdown matrisi üretiliyor. Yorum/uzlaşı üretmez; kaynak verisini görünür kılar. |
| Yöntem tasarımı denetim ajanı | ✅ İlk dilim | Kullanıcının yazdığı tasarımı araştırma deseni, örneklem, ölçüm, uygulama, analiz ve etik/tekrar üretilebilirlik alanlarında kontrol listesine çevirir. Veri/bulgu üretmez; eksikleri “netleştirilmeli” olarak raporlar. |
| Bibliyografik doğrulama ve arama | ✅ İlk dilim | Crossref DOI doğrulaması uyuşmazlıkları raporlar. Tekli arama sonucu forma aktarılır; seçili kaynaklar için toplu doğrulama önce yalnızca farkları gösterir, ardından alan listeli açık onayla kasaya yazar. Onay yoksa API yazmayı reddeder. Yalnızca yerel politikada dış servis kapalıdır. |
| Dergi stili kapsamı | ✅ İlk genişletme | Mevcut mühendislik, sağlık, sosyal bilimler ve Türkçe stillerine Nature, Science Partner Journals ve PLOS eklendi. Nature: sıralı üstsimge atıf, atıf sırasına göre numaralanan kaynakça ve beş yazarı aşan kayıtta ilk yazar + `et al.`. Science Partner Journals: sıralı köşeli parantez, makale kaynakçasında yıl;cilt(sayı):sayfa ve 11+ yazarda ilk 10 yazar + `et al.`. PLOS: sıralı köşeli parantez, ilk altı yazar + `et al.` ve DOI için `doi:` etiketi. Arayüz, tüm stilleri numaralı/yazar–tarih/dipnot gruplarında seçtirir; proje, dönüştürme aracı ve dışa aktarma aynı stili kullanır. Her kayıt ilgili kılavuzun standart biçimine rehberdir; dergiye özel istisnalar ayrıca doğrulanmalıdır. |
| Hakem değişiklik önizlemesi ve kanıt bağı | ✅ İlk dilim | Seçilen açık hakem maddeleri önce taslağı değiştirmeden birleşik fark önizlemesi üretir. Kullanıcı açıkça kabul ederse tam o aday metin kaydedilir; taslak değişmişse veya aynı onay yeniden kullanılırsa API reddeder. Her madde, metinde gerçekten bulunabilen hakem alıntısının karakter konumunu ve o pasajdaki bilinen citekey/sayfa kaynak bağlantılarını taşır; eşleşmeyen model alıntısı açıkça doğrulanmamış görünür. |
| Faz 1: Yazım alanı ve yapılandırılmış bloklar | ⚠️ Genişletildi | FIM kabul/ret, geri alma ve görünür oturum içi öneri geçmişi; başlıklar, listeler, Markdown tabloları, `\[LaTeX\]` denklemler, `![alt](url)` resimler, blok alıntıları, fenced-code blokları, yatay ayraçlar ve `[[...]]` atıf jetonları korunuyor. `draft.md` kanonik kalırken `drafts/document.json` blok kimliklerini saklar; editörde seçili blok güncelleme, yukarı/aşağı taşıma ve açık onaylı silme güvenli API ile yapılır. Model/API testleri tamamlandı; Chrome uzantı köprüsü bu oturumda erişilemediği için gerçek tarayıcı E2E testi hâlâ açık. |

Bu tablo her geliştirmeden sonra güncellenecek. `✅` yalnızca kod yolu ve en az bir doğrulama ile kontrol edilen maddeleri, `⚠️` kısmi uygulamayı, `⏳` henüz başlanmamış veya doğrulanmamış işi belirtir.

Not: `pytest` kök dizinde çalıştırılırsa `tools/test_offline.py` bir test modülü gibi keşfedilip `SystemExit` üretir. Doğru komut `python -m pytest tests` şeklindedir; araç betikleri ayrı komut olarak çalıştırılmalıdır.

## 1. Ürün hedefi

Kaynak okuma, literatür karşılaştırma, akademik yazım, atıf ve revizyonu aynı çalışma alanında birleştiren; kullanıcı istediğinde kendi bilgisayarındaki modellerle ve görev ajanlarıyla çalışabilen bir uygulama.

İlk sürüm için varsayım: Windows üzerinde tek kullanıcılı, tarayıcıdan erişilen yerel uygulama. Bulut modelleri isteğe bağlıdır. Çok kullanıcılı sunucu ve masaüstü paketleme sonraki aşamadır. “Yerel ajan” başlangıçta Ollama/LM Studio üzerinde çalışan araştırma, yazım ve değerlendirme ajanı anlamındadır; harici CLI ajanlarını bağlamak ayrı bir genişletme noktasıdır.

Öneri: mevcut Python/FastAPI ve kaynak kasası altyapısını koruyup kademeli geliştirmek. Öncelik güvenilir kayıt, kaynak kanıtı ve kontrollü ajan çalıştırmadır.

## 2. Mevcut durum

| Alan | Kodda bulunan temel | Geliştirilmesi gereken taraf |
|---|---|---|
| Sunucu | FastAPI, HTTP API, FIM için WebSocket/akış uçları | Büyük routes.py dosyasını alanlara ayırma, tutarlı hata sözleşmesi |
| Arayüz | HTML/CSS ve iki ana JavaScript dosyası, contenteditable editör; blok kimlikli taslak yan kaydı, seçili blok düzenleme/taşıma/silme denetimleri ve güvenilir otomatik kayıt | Daha zengin belge göçü ve blok davranışlarının tarayıcı tabanlı uçtan uca testi |
| Projeler | Makale başına kaynaklar, Markdown kasa, referanslar, taslak ve sürüm klasörleri; manifestli ZIP yedekleme/geri yükleme | Proje geçişinde taslak izolasyonu ve temiz makinede geri yükleme pilotu |
| Kaynak işleme | PDF/DOCX/TXT/MD okuma, sayfa bilgisi, Chroma ve embedding katmanı | PDF kanıtına doğrudan erişim, OCR, model değişiminde indeks yönetimi |
| Modeller | Ollama, LM Studio, OpenAI ve OpenRouter yönlendirmesi | Genel yerel uç nokta adaptörü, yetenek kontrolü, açık çalışma politikası |
| Ajanlar | Bölüm başına model/sağlayıcı seçimi, paralel üretim | İş kuyruğu, iptal, kalıcı durum, donanım sınırı ve görev bağımlılıkları |
| Atıflar | Citekey jetonları, stil dönüştürme, BibTeX/RIS ve kayıt denetimi | İddia-kaynak doğrulaması, bibliyografik doğrulama ve geniş stil desteği |
| Değerlendirme | Hakem rolleri, revizyon, stil araçları, açık kabul gerektiren değişiklik önizlemesi ve taslak/kaynak konumu bağı | Ölçülmüş kalite ve daha güçlü anlamsal kanıt değerlendirmesi |
| Dışa aktarma | Markdown, DOCX, LaTeX, BibTeX ve JSON kodu | Biçim/atıf tutarlılığı ve gerçek belgelerle görsel doğrulama |

Bu tablo kod incelemesini anlatır; bütün özelliklerin çalışan uygulamada doğrulandığı anlamına gelmez. Git çalışma alanında önceden yapılmış çok sayıda değişiklik vardır; geliştirmeye başlarken bunlar korunmalıdır.

## 3. Öncelikli bulgular

### P0 — Kaynak kaybı riski [✅ Çözüldü]

`backend/api/routes.py` içindeki `generate_paper`, `_remove_unused_references` çağırıyor. Bu işlev taslakta atıf almayan kayıtları, vektör parçalarını, kasa notlarını ve bazı özgün kaynak dosyalarını siliyor. Bir taslakta kullanılmayan kaynak araştırma kütüphanesinde kalmalıdır. Kaynakça filtreleme ile kütüphaneden silme ayrılmalı; silme ayrı, geri alınabilir kullanıcı işlemi olmalıdır.

### P0 — Taslak kaydı ve proje geçişi [✅ Çözüldü]

Taslak API'si ve bazı işlemlerde sürüm kaydı mevcut. Ancak editörün input dinleyicisi yalnızca sayaç/FIM işlemlerini tetikliyor; incelenen proje etkinleştirme akışı taslağı yüklemiyor. Form alanlarının localStorage'a yazılması makale metnini korumaz. Projeye bağlı otomatik kayıt, kayıt durumu, açılışta geri yükleme ve proje geçişi testleri gereklidir.

### P0 — Çalışma ortamı doğrulaması [✅ Çözüldü]

Proje `.venv` ortamında Python 3.11.9 ve `pytest 8.3.5` ile çalışır. Güncel doğrulama komutu `.venv\Scripts\python.exe -m pytest tests -q` olup 22 Eylül 2026 kontrolünde 128 test geçmiştir. `tools/check_frontend_handlers.py` 62 HTML handler bulmuş, eksik tanım raporlamamıştır. Araç betikleri test paketi değildir; yalnızca `tests` dizini hedeflenmelidir.

### P1 — Ajan eşzamanlılık sınırı etkisiz [✅ Çözüldü]

`backend/agents/orchestrator.py` içinde görevler semaphore'a girmeden `asyncio.create_task` ile başlatılıyor. Semaphore yalnızca önceden başlamış görevlerin beklenmesini sınırlandırıyor. Özellikle yerel modellerde RAM/VRAM baskısı doğurabilir. İzin, model çağrısından önce alınmalı; yerel sağlayıcı için başlangıçta tek eşzamanlı ağır iş seçilmelidir.

### P1 — Paylaşılan görev durumu [⚠️ Kısmi]

Orchestrator singleton nesnesinde ajanlar, sonuçlar ve proje kimliği tutuluyor. İki üretim isteği birbirinin durumunu değiştirebilir. Her çalıştırma kendi run_id, project_id, belge sürümü ve durum nesnesine sahip olmalıdır. Vektör deposundaki aktif proje varsayımı yerine işlerde açık proje kimliği taşınmalıdır.

### P1 — Model hatası metin gibi dönebiliyor [✅ Çözüldü]

`backend/models/model_manager.py` içindeki Ollama hata yedeği genel bir akademik devam metni döndürüyor. Başarısız model isteği başarılı üretim olarak görünmemeli; kullanıcıya yeniden deneme/model değiştirme seçeneği sunulmalı. Kaynak bulunamaması da ayrı durum olmalıdır.

### P1 — Atıf doğrulamasının kapsamı sınırlı [⚠️ Kısmi]

`backend/citations/audit.py` atıf anahtarlarını ve bazı metinsel atıfları kayıtlarla karşılaştırır. Citekey'li iddialarda sözcük örtüşmesini; aynı birimde tekil sayısal uyuşmazlığı ve açık olumsuzlama farkını ayrıca raporlar. Bu, kaynağın gerçekliğini, iddianın bilimsel doğruluğunu veya tam anlamsal desteğini kanıtlamaz. İlerleme belgesindeki “uydurma referans imkânsız” ifadesi mevcut uygulamanın garantisi olarak kullanılamaz. Stil dedektöründeki kalıp puanı da doğrulanmış bir AI yazarlık tespiti olarak sunulmamalıdır.

### P1 — Yerel kullanım sınırı [✅ Çözüldü]

Varsayılan host artık `127.0.0.1`; CORS yalnızca `http://127.0.0.1:8000` ve `http://localhost:8000` kökenlerini kabul eder. Ağ üzerinden kullanım ileride ayrı erişim kontrolüyle açıkça etkinleştirilmelidir. Yerel modda buluta otomatik geçiş yapılmaz.

## 4. Benzer ürünlerden alınacak yaklaşım [⚠️ Kısmi]

Jenni; kaynak kütüphanesi, metin içinde öneri, atıflı sohbet ve PDF içindeki kanıta erişimi aynı çalışma alanında sunuyor. Bizim için temel örnek, yazı ile dayandığı kanıtın birlikte görünmesidir. [Jenni resmî sitesi](https://jenni.ai/)

Paperpal; akademik dil düzenleme, kaynak araştırması/atıf ve gönderim öncesi kontrolleri birleştiriyor. Bizde revizyon paneli bu yönde geliştirilebilir. Ürünlerin pazarlama sayfaları bağımsız kalite ölçümü değildir. [Paperpal resmî sitesi](https://paperpal.com/)

Önerilen ayrışma: kullanıcıya ait kaynak kasası, Türkçe/İngilizce yazım, görev başına seçilebilir yerel/bulut model ve her önerinin kaynak/çalıştırma geçmişinin görünmesi.

Durum: Kaynak → kanıt → yazı zincirinin ilk dilimi, kaynaklı sohbet, PDF içindeki özgün sayfaya bağlantı ve kalıcı çalıştırma geçmişiyle tamamlandı. Kalan ana boşluk, anlamsal iddia-kanıt doğrulamasıdır.

## 5. Hedef mimari ve arayüz [✅ İlk dilim]

```text
Çalışma alanı: Kaynaklar | Makale editörü | Kanıt / Asistan / Ajanlar
                           |
                      FastAPI servisleri
                           |
             Proje + Belge + Kaynak + Atıf + İş yönetimi
                           |
                Ajan çalıştırıcısı ve model yönlendirici
                  /                           \
        Ollama / LM Studio              İsteğe bağlı bulut
                           |
           Kaynak dosyaları + SQLite kayıtları + Chroma indeksleri
```

- Backend korunmalı; API dosyaları projeler, belgeler, kaynaklar, işler ve sağlayıcılar olarak ayrılmalı.
- Editör; blok, başlık, tablo, denklem ve atıf kimliklerini saklayan yapılandırılmış belge modeline geçirilmeli. Editör kütüphanesi seçimi küçük bir prototiple yapılmalı; React/TypeScript geçişi zorunlu başlangıç koşulu değildir.
- Mevcut dosya kasası korunmalı. Görev durumu ve belge sürümleri için SQLite değerlendirilmeli; JSON/Markdown verileri ancak yedekli, sürümlü bir göçle taşınmalı.
- Kanıt kaydı en az source_id, chunk_id, sayfa/konum, alıntı, belge sürümü ve doğrulama durumunu taşımalı.
- Embedding model adı, boyutu ve indeks sürümü kayıtlı olmalı. Model değişiminde yeni indeks oluşturulmalı; doğrulama sonrası geçiş yapılmalı. Hashing yedeği semantik aramayla eşdeğer gösterilmemeli.

## 6. Yerel ajan tasarımı [✅ İlerliyor]

Üç çalışma seçeneği: yalnızca yerel, karma, bulut. Karma modda her görevin sağlayıcısı görünür; yalnızca yerel modda dış servis çağrıları engellenir. İlk model indirme/kurulum işlemleri çevrimdışı kullanım öncesi tamamlanır.

Model, metin üretim motorudur. Ajan ise modelin yanında görev talimatı, izinli araçlar, kaynak kapsamı ve çıktı sözleşmesidir. Aynı yerel model farklı rolleri sırayla çalıştırabilir.

| Ajan | Görevi | Temel çıktı |
|---|---|---|
| Literatür | Seçili kaynakları karşılaştırma | **İlk dilim hazır:** citekey, kasa özeti ve kanıt konumlu kaynaklı literatür matrisi |
| Taslak | Araştırma sorusundan bölüm planı | Düzenlenebilir plan |
| Yazım | Seçili kanıtlardan paragraf önerme | Atıflı öneri ve kullanılan kanıtlar |
| Yöntem | Verilen araştırma tasarımını inceleme | **İlk dilim hazır:** tasarım kapsamı kontrol listesi ve netleştirme soruları; bulgu üretmez |
| Atıf denetimi | Atıf ve kanıt eşleşmesini inceleme | Destekleniyor / çelişiyor / belirsiz raporu |
| Dil ve hakem | Dil, tutarlılık ve argüman inceleme | Kabul/ret yapılabilen değişiklikler |

Ajanlara başlat, iptal, yeniden dene, model değiştir ve sonuç karşılaştır kontrolleri eklenmeli. İş kayıtlarında süre, model, kaynak kapsamı ve hata saklanmalı. Araçlar görev bazında sınırlandırılmalı; kaynak içindeki metinler uygulama talimatı sayılmamalı. Ampirik sonuçlar kullanıcı verisi olmadan üretilmemeli; eksik veri görünür yer tutucu olmalıdır.

Ollama'nın uyumlu API'si ve LM Studio'nun yerel API'leri ortak sağlayıcı arayüzü için uygun başlangıç noktalarıdır. Yetkinlikler model ve uç nokta bazında test edilmelidir. [Ollama belgeleri](https://docs.ollama.com/api/openai-compatibility), [LM Studio belgeleri](https://lmstudio.ai/docs/developer)

Harici CLI ajanı bağlama sonraki aşamada eklenebilir: açık çalışma dizini, izinli araçlar, zaman sınırı, çıktı şeması ve iptal sözleşmesi gerekir. Bir endpoint'in yerel olması tek başına tüm araçlarının çevrimdışı olduğu anlamına gelmez.

## 7. Aşamalı geliştirme planı

Süreler tek geliştirici için kaba iş günü tahminidir; temiz kurulum ve donanım ölçümünden sonra güncellenmelidir. Fazlar sıralıdır; kesin teslim tarihi değildir.

| Faz | Tahmin | Teslimat | Kabul ölçütü |
|---|---|---|---|
| 0 — Güvenilir temel | 3–5 gün | Ortam, test tabanı, kaynak silmenin ayrılması, hata yönetimi, görev izolasyonu ve eşzamanlılık düzeltmesi | Üretim kütüphaneyi değiştirmez; iki proje işi karışmaz; model yoksa açık hata; sınır gerçekten uygulanır |
| 1 — Yazım çalışma alanı | 5–8 gün | Üç panelli arayüz, otomatik kayıt/geri yükleme, sürümler, öneri kabul/ret ve satır içi tamamlama | **İlerliyor:** FIM önerileri eski yanıt ve imleç kaymasına karşı korunuyor; otomatik kayıt, görünür öneri geçmişi ve geri alma var. `draft.md` yanında blok kimlikli `document.json` tutuluyor; seçili blok güncellenebiliyor, üst/alt komşusuyla yer değiştirebiliyor veya açık onayla silinebiliyor. Alıntı/fenced-code/yatay ayraç blokları da kimliği koruyarak taşınır. Kalan: erişilebilir Chrome oturumuyla gerçek tarayıcı E2E blok testi. |
| 2 — Kaynak ve kanıt | 5–8 gün | PDF görüntüleme, sayfa/alıntı bağlantısı, kaynaklı sohbet, indeks sürümü | **İlerliyor:** Tam kaynak indeksleme, kaynak dosyasına açılma, sohbet, citekey/sayfa atfı, claim-evidence raporu, embedding/index manifesti ve taranmış PDF sayfaları için OCR var. Claim-evidence, iddia metniyle aday parçaları arar ve en uygun alıntı/sayfa bağlantısını görünür kılar; açık sayısal/olumsuzlama çelişkilerini de işaretler. Kullanıcı tercihiyle çalışan model destekli anlamsal katman, yalnızca seçilmiş alıntılar üzerinde ihtiyatlı destek/çelişki/belirsizlik kararı verir. İnsan etiketleri hazır olduğunda `tools/claim_calibration.py` doğruluk, sınıf bazlı precision/recall/F1 ve karışıklık matrisi çıkarır. Kalan: küçük gerçek kaynak setinin insan etiketiyle kalibrasyonu. |
| 3 — Yerel ajan merkezi | 5–8 gün | Ollama/LM Studio adaptörleri, rol profilleri, kuyruk, iptal, yerel/karma politika | **İlerliyor:** Makale üretimi `run_id` ile kuyruğa alınır, iptal edilir ve kalıcı geçmişten izlenir; yeniden başlatılan uygulama yarım işleri açıkça `interrupted` işaretler. LM Studio, anahtarsız OpenAI-uyumlu yerel sağlayıcı olarak ayarlanabilir; yerel politikada loopback denetimi vardır. Geçici hatalarda başarısız bölümler bir kez otomatik yeniden denenir; projeler arası vektör bağlamı karışmaz. Literatür matrisi ve yöntem tasarımı kontrolü eklendi; taslak/yazım/hakem rollerinin girdi, çıktı ve citekey kapsam sözleşmeleri çalıştırma sonucunda görünür. Gerçek Ollama ile tek-bölüm pilotu `vibethinker-3b` modelinin istemdeki örnek `CiteKey` metnini dış kapsam atfı olarak kopyaladığını yakaladı; sözleşme ihlali doğru işaretlendi. `gemma4:12b` aynı kapsamla 25 saniyelik sınırı aşarak kontrollü zaman aşımına düştü; Python süreci kalmadı. Tekrarlanabilir pilot komutu süre sınırıyla eklendi. Kalan: daha uygun bir gerçek modelle rol bağımlılığı ve çalışma süresi pilotu. |
| 4 — Akademik iş akışı | 5–8 gün | Literatür matrisi, bibliyografik doğrulama/arama, geniş stil motoru, hakem revizyonu ve export iyileştirmesi | **İlerliyor:** Literatür matrisi kaynaklı/kanıt konumlu üretiliyor. Crossref DOI doğrulama/arama var; toplu farklar görünür, kullanıcı alan listesini onaylamadan kasaya yazılmaz. Seçili hakem düzeltmeleri fark önizlemesinden sonra açık onayla uygulanır; doğrulanabilir alıntıların taslak konumu ve ilgili kaynak sayfası görünür. Nature, Science Partner Journals ve PLOS'un standart numaralı stilleri eklendi. Kalan: diğer gerçek dergi biçimleri ve gerçek belge export denetimi. |
| 5 — Dağıtım ve pilot | 3–5 gün | Windows başlatma/paketleme, yedekleme, performans ölçümü, gerçek makale pilotu | **İlerliyor:** Kasa yedeği oluşturulup farklı proje kimliğiyle API üzerinden geri yüklendi; manifest bütünlüğü ve güvenli arşiv yolu denetleniyor. `setup_windows.ps1`, desteklenen Python'u bulur, izole ortamı oluşturur, bağımlılıkları kurar ve testleri çalıştırır; `-SmokeTest` seçeneği sağlık, proje, kaynak, atıf, hakem, dışa aktarma ve RAG akışlarını çevrimdışı dener. Duman testi her beklenen HTTP durumunu doğrular; model kapalı senaryosunda RAG'in başarılı içerik yerine yeniden denenebilir `model_unavailable` hatası döndürmesini de denetler. `run_app.bat` artık genel Python'a düşmez veya port 8000'i kullanan başka bir işlemi sonlandırmaz. Çevrimdışı API duman testi de sabit çalışma dizinine yazmadan, sistem geçici alanında üst süreç tarafından temizlenerek çalışır. Kalan: temiz makinede kurulum/geri yükleme ve büyük kaynak kasasında bellek-gecikme raporu. |

İlk kullanılabilir sürümün sınırı Faz 0–3'tür: yaklaşık 18–29 iş günü. Faz 4–5 ile toplam yaklaşık 26–42 iş günü. OCR ve gelişmiş tablolar gibi ek işler bu tahminleri artırabilir.

### Kalan iş özeti (22 Eylül 2026)

1. Yapılandırılmış belge modeli: Markdown kanonik veri olarak korunurken blok kimlikleri, seçili blok güncelleme, üst/alt komşuyla taşıma ve açık onaylı silme; ayrıca alıntı, fenced-code ve yatay ayraç blokları hazırdır. Kalan tek doğrulama, erişilebilir Chrome oturumuyla gerçek tarayıcı E2E blok testidir; bu oturumda Chrome uzantı köprüsü erişilemedi.
2. Kanıt doğrulaması: iddia metniyle aday alıntı/sayfa bağlantısı ve isteğe bağlı, kanıtla sınırlı model destekli anlamsal inceleme hazırdır. İnsan etiketli kararları ölçen yerel kalibrasyon aracı da hazırdır. Kalan: küçük gerçek kaynak setinde insan etiketiyle hata/kararsızlık oranının kalibrasyonu; bilimsel doğruluk iddiası verilmeyecektir.
3. Ajan rolleri: taslak/yazım/hakem için girdi, çıktı ve kanıt kapsam sözleşmeleri; kapsam dışı citekey raporu; kuyrukta iptal ve yalnızca yeniden denenebilir hata tekrar denemesi doğrulandı. `tools/pilot_agent_role.py`, gerçek Ollama ile tek bölüm/kaynak kapsamı pilotu çalıştırır ve süre sınırını uygular. `vibethinker-3b` örneğinde dış kapsam `CiteKey` atfı başarıyla yakalandı; `gemma4:12b` 25 saniyelik sınırı kontrollü aştı. Kalan: daha uygun gerçek modellerle rol bağımlılığı ve çalışma süresi pilotu.
4. Akademik iş akışı: Nature, Science Partner Journals ve PLOS dışındaki gerçek dergi biçimleri ve bunların özel istisnaları. Hakem değişiklik önizlemesi/kabul akışı, doğrulanabilir taslak-kaynak bağı ve Crossref önerilerinin toplu, açık onaylı uygulaması hazırdır.
5. Dışa aktarma: API akışı Markdown, DOCX, LaTeX, BibTeX ve JSON dosyası ürettiğini doğruluyor; ancak gerçek örnek belgelerde sayfa düzeni, görsel öğe ve kaynakça için görsel DOCX doğrulaması gerekir. Bu oturumda belge becerisinin zorunlu çalışma zamanı bağımlılığı sunulmadığından o görsel kontrol dürüstçe beklemede bırakıldı.
6. Dağıtım/pilot: Windows için izole ortam kuran ve test eden başlatma betiği; `-SmokeTest` ile çağrılabilen, sabit kullanıcı verisi bırakmayan çevrimdışı API duman testi hazır. Temiz makinede geri yükleme, RAM/VRAM-gecikme ölçümü ve küçük gerçek kaynak setiyle pilot hâlâ gerekir. API üzerinde yedek oluşturma/indirme ve yeni kimlikle geri yükleme doğrulandı.

## 8. İlk geliştirme paketi

1. Mevcut değişiklik ve verileri koruyarak temiz Python ortamı oluştur; test tabanını yeniden ölç.
2. Makale üretiminden kaynak silme yan etkisini kaldır; kaynak sayısı ve dosya bütünlüğü regresyonunu doğrula.
3. Otomatik taslak kaydı ve proje bazında geri yüklemeyi bağla; bekleyen kaydın yanlış projeye gitmesini önle.
4. Her çalıştırma için bağımsız orchestrator durumu oluştur; semaphore'u gerçek model çağrısını kapsayacak yere taşı.
5. Model/arama hatalarını yapılandırılmış sonuçlara dönüştür; başarısızlığı başarılı akademik içerik olarak göstermeyi kaldır.
6. Tek bir yerel modelle kaynak yükleme → kanıt bulma → paragraf önerme → kabul → yeniden açma → DOCX dışa aktarma akışını doğrula.

## 9. İlk sürüm dışında tutulacaklar

Gerçek zamanlı ortak düzenleme, abonelik/ödeme, mobil uygulama, kurum yönetimi, tam sistematik derleme otomasyonu ve harici CLI ajan pazar yeri ilk sürümün kapsamı değildir. Evrensel intihal kontrolü ve güvenilir AI yazarlık tespiti de mevcut yerel kalıp kontrollerinden türetilemez.

Model boyutu, varsayılan eşzamanlılık ve büyük PDF performansı RAM/VRAM ölçümü sonrasında belirlenmelidir. İlk pilot, kullanıcının alanından küçük bir gerçek kaynak setiyle yapılmalı; ölçümler daha sonra büyük kasaya genişletilmelidir.
