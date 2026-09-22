# Proje Durumu — Akademik Yazım Asistanı (h:\makal)

> Bu dosya, geliştirme sürecinin nerede kaldığını kaydeder. Yeni bir oturumda
> önce burayı okuyun.

**Son güncelleme:** 2026-09-15
**Durum:** A1–A11 tamamlandı. Son doğrulama: **87 test OK**, arayüz sözleşmeleri
temiz (44/44 HTML handler tanımlı, frontend'in çağırdığı 33 API yolunun
tamamı backend'de mevcut), uçtan uca API akışı (yükleme → not → atıf →
hakem → düzeltme → export) ve sağlayıcı anahtarı kaydetme akışı çalışıyor.

---

## 1) Ne yapıldı (özet)

Kullanıcı isteği 5 başlıktı: (1) makale başına ayrı kasa/Obsidian vault,
(2) hafıza dostu RAG, (3) dergi bazlı referans formatı seçimi,
(4) insansı yazım / AI izi temizliği, (5) hakemlik + elle/otomatik düzeltme.

| Aşama | İçerik | Durum |
|---|---|---|
| A1 | Kasa (proje) altyapısı + makale başına izole vektör DB (LRU) | ✅ |
| A2 | Obsidian uyumlu MD kasa üretimi (not, frontmatter, index, kavram notu) | ✅ |
| A3 | 13 dergi/referans stili + citekey jetonu + BibTeX/RIS + denetim | ✅ |
| A4 | AI izi dedektörü + insansılaştırıcı (deterministik + model) | ✅ |
| A5 | 6 hakem personalı panel + madde madde uygulama + tur döngüsü | ✅ |
| A6 | Arayüz: kasa barı, vault gezgini, referans paneli, stil/hakem panelleri | ✅ |
| A7 | Test takımı (84 test) | ✅ |
| A8 | Servis sağlayıcılar: Ollama + OpenAI + **OpenRouter** | ✅ |
| A9 | Referans formatı menüsünün görünür/dolu olması (kısa etiket + ipucu) | ✅ |
| A10 | **API anahtarı girme penceresi** (arayüzden `.env`'e kayıt, anında etkin) | ✅ |
| A11 | Sağlayıcıya göre model listesi + embedding modellerinin süzülmesi | ✅ |

### Yeni dosyalar

```
backend/projects/project_store.py     # kasa CRUD, klasör iskeleti, project.json
backend/projects/vault.py             # Obsidian MD notları, frontmatter, chunk, index
backend/citations/styles.py           # 13 stil, deterministik atıf/kaynakça üretimi
backend/citations/reference_store.py  # references.json, dedupe, citekey, BibTeX/RIS
backend/citations/extractor.py        # belgeden künye çıkarımı (+opsiyonel LLM)
backend/citations/audit.py            # uydurma atıf / atıfsız kaynak denetimi
backend/style/profiles.py             # yazım profilleri + AI izi kalıp sözlüğü
backend/style/detector.py             # AI izi skoru (deterministik metrikler)
backend/style/humanizer.py            # klişe temizliği + ritim çeşitlendirme
backend/review/reviewer_panel.py      # 6 hakem personalı, yapılandırılmış rapor
backend/review/revision_engine.py     # madde uygulama, sürüm/diff, geri alma
backend/export/exporters.py           # MD / DOCX / LaTeX / BibTeX / JSON
backend/rag/embedder.py               # lazy + yedekli embedding (ST -> hashing)
frontend/app-workspace.js             # kasa/referans/stil/hakem arayüz mantığı
frontend/workspace.css                # yeni arayüz stilleri
tests/test_citations.py               # 17 test
tests/test_projects.py                # 15 test
tests/test_humanizer.py               # 11 test
tests/test_reviewer.py                # 15 test
tests/test_api_flow.py                # 12 test (uçtan uca API)
tests/test_providers.py               # 12 test (Ollama/OpenAI/OpenRouter)
```

### Servis sağlayıcılar (A8)

| Sağlayıcı | Anahtar | Not |
|---|---|---|
| `ollama` | gerekmez | Yerel modeller; **FIM (satır içi tamamlama) yalnızca burada çalışır** |
| `openai` | `OPENAI_API_KEY` | OpenAI API |
| `openrouter` | `OPENROUTER_API_KEY` | OpenAI-uyumlu; tek anahtarla çoklu model (Claude, Gemini, Llama, Qwen…) |

- `.env`'de anahtar tanımlı değilse arayüz sağlayıcıyı **"— anahtar yok"**
  etiketiyle gösterir; seçilirse üretim yerine **açıklayıcı yapılandırma
  mesajı** döner (sessizce sahte akademik metin üretilmez).
- Sağlayıcı değişince RAG/hakem/bölge model listeleri o sağlayıcının
  modelleriyle yenilenir (`provider:model` öneki kullanılmaz; sağlayıcı ayrı
  alandan gönderilir).
- Yeni uç noktalar: `GET /api/providers`, `GET /api/models` (artık
  `openrouter` + `providers` durumu döner).

### Referans formatı menüsü (A9)

- Etiketler kısaltıldı (`IEEE`, `Elsevier (Numaralı)`, `TR Dizin (Türkçe)`…):
  uzun etiketler açılır menüde kesiliyor ve seçici boş görünüyordu; dergi/alan
  bilgisi artık **tooltip** ve menünün yanındaki **ipucu satırında** gösterilir.
- API erişilemezse JS içindeki `FALLBACK_CITATION_STYLES` listesi devreye girer
  → menü hiçbir durumda boş kalmaz.
- CSS: `.compact-select` min-genişlik 150px, `#citation-style` 170px.

### API anahtarı penceresi (A10)

- Üst barda **🔑 API Anahtarları** düğmesi → OpenAI / OpenRouter / Ollama
  için anahtar, base URL ve varsayılan model girilir.
- Kaydedince sunucu `.env` dosyasını **günceller** (diğer satırlar ve yorumlar
  korunur) ve `settings` + `model_manager` nesnelerine **anında** uygular;
  sunucuyu yeniden başlatmak gerekmez.
- Anahtar arayüze asla açık dönmez; `sk-or-…6789` gibi **maskeli** gösterilir.
  Boş bırakılan alan mevcut değeri korur; "Anahtarı Sil" ile temizlenir.
- Uç noktalar: `GET/POST /api/settings/providers`,
  `DELETE /api/settings/providers/{provider}`.
- Anahtar yokken üretim çağrısı **sahte akademik metin üretmez**; açıklayıcı
  yapılandırma mesajı döner ve insansılaştırıcı bunu "üretim sonucu" saymaz
  (`humanizer._looks_degraded` içinde ayrıca kontrol edilir).

### Sağlayıcıya göre model listesi (A11)

- Sağlayıcı değişince `rag-model`, `region-model` ve bölüm ajanı menüleri o
  sağlayıcının modelleriyle yenilenir (uygulama açılışında da 2 kez tazelenir,
  çünkü `app.js`'in ilk model yüklemesi gecikebiliyor).
- **Embedding modelleri süzülür** (`embed`, `bge`, `mxbai`, `nomic`, `minilm`,
  `gte-`, `e5-`, `rerank`): metin üretemeyen modeller artık seçilemiyor.
- Anahtarı olmayan sağlayıcıda yedek model listesi gösterilir; sağlayıcı
  menüsünde "— anahtar yok" etiketi çıkar.
- `?v=` önbellek sürümleri **20260916**'ya yükseltildi (tarayıcı eski JS'i
  kullanıp model listesini güncellemiyordu).

### Değiştirilen dosyalar

- `config.py`: PROJECTS_ROOT, MAX_OPEN_VECTOR_DBS, VAULT_CHUNK_*, EMBEDDER_BACKEND,
  DEFAULT_CITATION_STYLE, DEFAULT_STYLE_PROFILE, MAX_REVISION_ROUNDS,
  STYLE_TRACE_THRESHOLD eklendi.
- `backend/rag/vector_store.py`: proje bazlı koleksiyon (`proj_<id>`), LRU ile
  sınırlı açık kasa, metadata filtresiyle silme, eski DB'yi taşıma (`migrate_legacy`).
- `backend/rag/retriever.py`: iki aşamalı getirim (hafif indeks → parça) + MMR.
- `backend/agents/*`: atıf jetonu protokolü, stil profili, kasa bağlamı.
- `backend/api/routes.py`: 61 rota (kasa, vault, referans, atıf, stil, hakem,
  sürüm, export, sistem durumu).
- `frontend/index.html`: kasa barı + 5 yeni modal + vault/referans/stil/hakem panelleri.
- `frontend/app.js`: değişmedi (yalnızca editör/FIM/yükleme katmanı).

---

## 2) Kritik teknik kararlar

1. **Uydurma referans imkânsız:** Model serbest atıf yazmaz; `[[@CiteKey]]`
   jetonu üretir. Dönüşüm `citations/styles.py` içinde **LLM'siz** yapılır ve
   kaynakça yalnızca `references.json`'dan çıkar. Bilinmeyen anahtar sessizce
   kabul edilmez, raporda "eşleşmeyen anahtar" olarak görünür.
2. **Hafıza dostu RAG:** Vektörleme ham PDF yerine kasa notlarından yapılır
   (chunk 300 karakter). Getirim iki aşamalıdır: önce hafif indeks
   (başlık/etiket/TL;DR), sonra yalnızca seçilen kaynakların parçaları.
   Kasalar LRU ile en fazla `MAX_OPEN_VECTOR_DBS=2` açık tutulur.
3. **Yedekli embedding:** `sentence-transformers` yüklenemezse deterministik
   hashing embedder'a düşülür; uygulama asla import hatasıyla çökmez.

---

## 3) Ortam gerçekleri (DİKKAT)

- Kurulu sürümler: `fastapi 0.141.1`, `starlette 1.4.1`, `pydantic 2.13.4`,
  `chromadb 0.5.0`, `numpy 1.26.4`, `torch 2.11.0+cu128`.
- `requerement.txt` içindeki `fastapi==0.111.0` **gerçek kurulumla uyuşmuyor**;
  dosya güncellendi.
- **`sentence-transformers` bu ortamda çalışmıyor:**
  `huggingface-hub==1.26.0` sürümü `transformers` ile uyumsuz
  (`huggingface-hub>=0.34.0,<1.0` gerekiyor). Bu yüzden sistem şu an
  **hashing embedder** ile çalışıyor.
  Düzeltmek için: `pip install "huggingface-hub<1.0"`
- Chroma istemcisi kapatılırken **`reset()` kesinlikle çağrılmamalı**
  (tüm koleksiyonları siler) ve `_system.stop()` de çağrılmamalı (paylaşılan
  sistem durdurulunca sonraki istemciler "Component not running" hatası verir).
  Bu tuzak `vector_store._close_client` içinde yorumla belgelenmiştir.
- FastAPI 0.141'de `app.routes` dahil edilen router'ları düzleştirmez;
  rota listesi için `app.openapi()["paths"]` kullanın.
- `backend/projects/__init__.py` ve `backend/citations/__init__.py` içinde
  **singleton re-export edilmemeli**: aksi halde `project_store` / `reference_store`
  alt modülleri gölgelenir ve `unittest.mock.patch` hedefleri çalışmaz.

---

## 4) Doğrulama komutları

```powershell
cd h:\makal

# 1) Tüm test takımı (87 test)
python -m unittest discover -s tests -t .

# 2) Arayüz sözleşmeleri
python tools\check_frontend_handlers.py   # HTML onclick'lerinin JS karşılığı var mı
python tools\check_api_contract.py        # frontend'in çağırdığı her /api yolu backend'de var mı

# 3) Uçtan uca API duman testi (Ollama gerektirmez, sahte model ile)
python tools\smoke_api.py                 # sonuç: _smoke_api_out.txt
```

---

## 5) Kalan işler / sonraki adımlar

- [ ] `huggingface-hub` sürümünü düşürüp gerçek semantik embedding'i devreye
      almak (`pip install "huggingface-hub<1.0"`), ardından `vault/reindex-vectors`.
      NOT: Ekran görüntüsünde embedder "Semantik embedding" görünüyor, yani bu
      düzeltme kullanıcı tarafında yapılmış olabilir; `GET /api/system/status`
      ile doğrulanabilir.
- [ ] OpenRouter kullanmak için arayüzdeki **🔑 API Anahtarları** penceresine
      anahtarı girmek yeterli (`.env`'e yazılır, sunucu yeniden başlatılmaz).
- [ ] `data/papers` altındaki ~150 PDF'i toplu aktaran içe aktarma komutu
      (tek tek UI yüklemesi yavaş).
- [ ] Kullanıcının kendi yazdığı 1-3 paragrafı "ses örneği" olarak kaydetme
      (backend hazır: `voice_sample`; arayüz alanı eksik).
- [ ] Gerçek model ile hakem paneli/insansılaştırma kalite testi
      (şu ana kadar hep çevrimdışı fallback ile test edildi).
- [ ] Alıntılarda gerçek PDF sayfa numarası çıkarımı
      (şu an not içindeki `(p. X)` işaretleri kullanılıyor).

---

## 6) Kullanıcı akışı (çalışan senaryo)

1. **Yeni Kasa** → başlık, konu, amaç, **referans formatı (dergi stili)**,
   yazım profili, hedef dergi, dil seçilir.
2. **Kaynak yükleme** (PDF/DOCX/TXT) → sistem künyeyi çıkarır, `references.json`'a
   ekler, `vault/sources/<CiteKey>.md` notunu üretir, notu vektörler.
3. Kasa klasörü **doğrudan Obsidian ile açılabilir**:
   `data/projects/<kasa>/vault`
4. Metin üretimi (RAG bölüm, paralel ajanlarla tam makale) → atıflar
   `[[@CiteKey]]` jetonu olarak çıkar.
5. **Atıfları Dönüştür** → seçilen dergi formatına deterministik dönüşüm +
   kaynakça; eşleşmeyen anahtarlar uyarı olarak gösterilir.
6. **AI İzi Analizi / İnsansılaştır** → 0-100 skor ve kural bazlı + model bazlı
   temizlik (atıf jetonları korunur).
7. **Hakemleri Çalıştır** → 6 personalı rapor; maddeler seçilip
   **Seçilenleri Uygula** (elle) veya **Otomatik Tur** (ölç-düzelt-doğrula,
   iyileşme yoksa geri alma) ile düzeltilir; sürüm + diff kaydedilir.
8. **Dışa Aktar** → md / docx / tex / bib / json.

![alt text](image.png)
