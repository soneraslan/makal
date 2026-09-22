"""API uçtan uca duman testi (Ollama olmadan)."""
import io
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.abspath("."))

# Chroma, Windows'ta veritabanı dosyasını onu açan süreç yaşarken kilitli
# tutabilir. Ana süreç geçici alanı sahiplenir; API duman testi çocuk süreçte
# çalışır ve çocuk bittikten sonra ana süreç klasörü güvenle temizler.
if os.environ.get("MAKAL_SMOKE_CHILD") != "1":
    with tempfile.TemporaryDirectory(prefix="makal-api-smoke-") as temporary:
        child_env = os.environ.copy()
        child_env["MAKAL_SMOKE_CHILD"] = "1"
        child_env["MAKAL_SMOKE_PROJECTS_ROOT"] = temporary
        completed = subprocess.run([sys.executable, __file__], env=child_env)
    raise SystemExit(completed.returncode)

TMP = os.environ["MAKAL_SMOKE_PROJECTS_ROOT"]

import config

config.settings.PROJECTS_ROOT = TMP
config.settings.DEBUG = False

from backend.projects.project_store import project_store
project_store.root = TMP


async def _offline_list():
    return []


async def _offline_chat(*args, **kwargs):
    raise RuntimeError("offline api smoke test")


from backend.models import model_manager as mm_mod

mm_mod.model_manager.ollama_chat = _offline_chat
mm_mod.model_manager.list_ollama_models = _offline_list


from fastapi.testclient import TestClient
from app import app

client = TestClient(app)
OUT = []


def log(*args):
    OUT.append(" ".join(str(a) for a in args))


def json_of(response):
    try:
        return response.json()
    except Exception:
        return {"_raw": response.text[:200]}


def checked(response, label, expected_status=200):
    """Beklenmeyen HTTP yanıtını duman testi başarısızlığına dönüştür."""
    if response.status_code != expected_status:
        raise RuntimeError(
            f"{label}: beklenen HTTP {expected_status}, alınan {response.status_code}: "
            f"{response.text[:300]}"
        )
    return json_of(response)


# 1) Sağlık ve sistem durumu
health_response = client.get("/api/health")
checked(health_response, "health")
log("health:", health_response.status_code)
status = checked(client.get("/api/system/status"), "system/status")
log("system/status:", status["embedder"], "| projeler:", status["projects"]["count"])

# 2) Kasa oluştur
resp = client.post("/api/projects", json={
    "title": "Q&P Çeliklerinde Kalıntı Östenit ve TRIP Etkisi",
    "topic": "quenching and partitioning steels",
    "objective": "kalıntı östenit kararlılığının sünekliğe etkisi",
    "citation_style": "elsevier_num",
    "style_profile": "technical_engineering",
    "target_journal": "Materials Science and Engineering: A",
    "project_id": "qp-calismasi",
})
created = checked(resp, "proje olustur")
log("proje olustur:", resp.status_code, created.get("project", {}).get("id"))
pid = "qp-calismasi"

# 3) Kaynak yükle
source_text = (
    "Carbon partitioning into austenite after martensite transformation\n"
    "J. G. Speer, D. K. Matlock, B. C. De Cooman\n"
    "Acta Materialia, 2003\n"
    "doi:10.1016/S1359-6454(02)00560-8\n\n"
    "Abstract\n"
    "A new quenching and partitioning process is proposed in which carbon partitions "
    "from supersaturated martensite into retained austenite. The retained austenite "
    "fraction reached 12 vol.% after partitioning at 400 C for 10 s. Silicon suppresses "
    "carbide precipitation and stabilizes austenite at room temperature, which improves "
    "the ductility of the steel.\n"
    "Keywords: quenching, partitioning, retained austenite\n\n"
    "1. Introduction\n"
    "Advanced high strength steels require a balance of strength and ductility.\n"
).encode("utf-8")

resp = client.post(
    f"/api/documents/upload?project_id={pid}",
    files={"file": ("Speer2003_partitioning.txt", io.BytesIO(source_text), "text/plain")},
)
upload = checked(resp, "kaynak yukle")
log("yukleme:", resp.status_code, "| citekey:", upload.get("citekey"),
    "| chunk:", upload.get("chunks_added"), "| not:", upload.get("note_path"))

# 4) Referanslar ve kaynakça
refs = checked(client.get(f"/api/projects/{pid}/references?style=elsevier_num"), "referanslar")
log("referans sayisi:", refs.get("count"), "| ilk:",
    str(refs.get("references", [{}])[0].get("formatted", ""))[:90])
bib = checked(client.get(f"/api/projects/{pid}/bibliography"), "kaynakca")
log("kaynakca stil:", bib.get("style_label"), "| girdi:", bib.get("count"))

# 5) Vault ağacı
tree = checked(client.get(f"/api/projects/{pid}/vault/tree"), "vault agaci")
log("vault agaci:", [n["name"] for n in tree.get("tree", [])],
    "| not sayisi:", tree.get("stats", {}).get("notes"))

# 6) Stil analizi + insansılaştırma
bad_text = ("It is important to note that the process plays a crucial role. Moreover, "
            "this is a testament to modern metallurgy. Bu yöntem kritik bir rol oynamaktadır.")
analysis = checked(client.post("/api/style/analyze",
                               json={"text": bad_text, "profile": "technical_engineering"}), "stil analizi")
log("stil skoru:", analysis.get("ai_trace_score"), analysis.get("risk_level"))

human = checked(client.post("/api/style/humanize",
                            json={"text": bad_text, "project_id": pid, "use_model": False}), "insansilastirma")
log("humanize:", human["before"]["ai_trace_score"], "->", human["after"]["ai_trace_score"])

# 7) Atıf dönüşümü ve denetimi (gerçek citekey kullanılır)
citekey = upload.get("citekey")
draft = (
    "## 1. Giriş\n\n"
    f"Kalıntı östenit miktarı bölümlenme sıcaklığı ile kontrol edilir [[@{citekey}|2611]]. "
    f"Silisyum karbür çökelmesini bastırır [[@{citekey}]].\n\n"
    "## 2. Yöntem\n\n"
    f"Numuneler 400 C'de bölümlenmiştir [[@{citekey}]]. It is important to note that "
    "the process plays a crucial role in the final properties.\n"
)
conv = checked(client.post("/api/citations/reformat", json={
    "text": draft, "target_format": "elsevier_num", "project_id": pid,
}), "atif donusumu")
log("donusum:", conv.get("format_label"), "| kaynakca girdisi:", len(conv.get("entries", [])))
log("donusen metin:", str(conv.get("converted_text"))[:160].replace("\n", " "))

audit = checked(client.post("/api/citations/audit", json={
    "text": draft + " Ayrica (Yok & Yok2, 1900) calismasi vardir.", "target_format": "elsevier_num",
    "project_id": pid,
}), "atif denetimi")
log("atif denetimi:", audit.get("score"), "| bulgular:",
    [f["type"] for f in audit.get("findings", [])])

# 8) Hakem paneli (çevrimdışı -> deterministik)
panel = checked(client.post(f"/api/projects/{pid}/review/panel", json={
    "draft": draft, "personas": ["language", "citation", "skeptic"], "round_number": 1, "save": True,
}), "hakem paneli")
report = panel.get("report", {})
log("hakem paneli:", len(report.get("items", [])), "madde |",
    report.get("summary", {}).get("recommendation_label"), "| kayit:", panel.get("report_label"))
log("maddeler:", [(i["id"], i["severity"], i["persona"]) for i in report.get("items", [])[:5]])

# 9) Tüm maddeleri elle uygula (model kapalı)
apply_res = checked(client.post(f"/api/projects/{pid}/review/apply", json={
    "draft": draft, "items": report.get("items", []), "auto": False,
    "use_model": False, "round_number": 1,
}), "manuel hakem uygulama")
log("elle uygulama:", apply_res.get("changed"), "| uygulanan:",
    len(apply_res.get("applied", [])), "| atlanan:", len(apply_res.get("skipped", [])),
    "| diff:", apply_res.get("diff_path"))
log("son skor:", apply_res.get("after", {}).get("ai_trace_score"))

# 10) Otomatik tur (ölç-düzelt-doğrula)
auto_res = checked(client.post(f"/api/projects/{pid}/review/apply", json={
    "draft": draft, "items": report.get("items", []), "auto": True,
    "use_model": False, "round_number": 2,
}), "otomatik hakem uygulama")
log("otomatik tur:", auto_res.get("changed"), "| geri alindi:", auto_res.get("rolled_back"),
    "| iyilesme:", auto_res.get("improvement"))

# 11) Taslak + sürümler + export
saved = client.post(f"/api/projects/{pid}/draft", json={
    "content": auto_res.get("text", draft), "save_version_file": True})
checked(saved, "taslak kaydet")
log("taslak kaydet:", saved.status_code)
log("surumler:", len(checked(client.get(f"/api/projects/{pid}/versions"), "surumler").get("versions", [])))
for fmt in ("md", "docx", "tex", "bib", "json"):
    r = checked(client.post(f"/api/projects/{pid}/export", json={"format": fmt}), f"export {fmt}")
    log(f"export {fmt}:", r.get("status"), r.get("filename"), r.get("size"))

# 12) RAG üretimi: çevrimdışı model hatası başarılı içerik gibi görünmemeli.
rag = checked(client.post("/api/rag/generate", json={
    "query": "kalıntı östenit kararlılığı", "project_id": pid, "section_type": "introduction",
}), "rag model yok", expected_status=503)
if rag.get("code") != "model_unavailable" or not rag.get("retryable"):
    raise RuntimeError(f"rag model yok: beklenmeyen hata sözleşmesi: {rag}")
log("rag uretimi:", rag.get("code"), "| yeniden denenebilir:", rag.get("retryable"))

# 13) İstatistikler
stats = checked(client.get(f"/api/projects/{pid}"), "kasa istatistikleri")
log("kasa stats:", stats.get("stats"), "| vektor:",
    stats.get("vectors", {}).get("total_chunks"))

print("\n".join(OUT))
print("OK")
