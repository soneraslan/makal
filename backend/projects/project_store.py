"""
Proje (Kasa) Yöneticisi - Her makale için izole çalışma alanı.

Her makale `data/projects/<project_id>/` altında kendi kasa (vault),
kendi vektör veritabanı ve kendi referans listesiyle yaşar. Bu sayede
150+ kaynak PDF olsa bile hafızada yalnızca aktif makalenin kasası kalır.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime
from typing import Dict, List, Optional

from config import settings

# Kasa iskeleti - proje oluşturulurken hazırlanan alt klasörler
PROJECT_SUBDIRS = (
    "sources",
    "vault/sources",
    "vault/concepts",
    "vault/quotes",
    "vectordb",
    "drafts/versions",
    "reviews",
    "exports",
)

_TR_MAP = str.maketrans(
    {"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
     "Ç": "c", "Ğ": "g", "İ": "i", "Ö": "o", "Ş": "s", "Ü": "u"}
)


def slugify(text: str, fallback: str = "proje", max_len: int = 60) -> str:
    """Türkçe karakterleri sadeleştirip dosya sistemi güvenli slug üretir."""
    text = (text or "").strip().translate(_TR_MAP).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return (text[:max_len].strip("-") or fallback)


def now_iso() -> str:
    """ISO formatlı zaman damgası."""
    return datetime.now().isoformat(timespec="seconds")


BACKUP_FORMAT_VERSION = 1


class ProjectStore:
    """
    Makale kasalarının (projelerin) merkezi yöneticisi.

    Disk düzeni:
        data/projects/<project_id>/
            project.json      -> kasa ayarları (stil, referans formatı, dil...)
            sources/          -> orijinal PDF/DOCX
            vault/            -> Obsidian uyumlu MD kasası
            references.json   -> referans kayıtları
            vectordb/         -> kasa bazlı ChromaDB
            drafts/, reviews/, exports/
    """

    def __init__(self, root: Optional[str] = None):
        self.root = os.path.abspath(root or settings.PROJECTS_ROOT)
        os.makedirs(self.root, exist_ok=True)

    # ─── Yol Yardımcıları ─────────────────────────────────────────────
    def _safe_id(self, project_id: str) -> str:
        """Proje kimliğini dosya sistemi güvenli hale getirir."""
        pid = slugify(project_id or settings.DEFAULT_PROJECT_ID)
        return pid or settings.DEFAULT_PROJECT_ID

    def project_dir(self, project_id: str) -> str:
        return os.path.join(self.root, self._safe_id(project_id))

    def sub_path(self, project_id: str, *parts: str) -> str:
        """Kasa içindeki bir yolun mutlak karşılığını döndürür."""
        return os.path.join(self.project_dir(project_id), *parts)

    def meta_path(self, project_id: str) -> str:
        return os.path.join(self.project_dir(project_id), "project.json")

    def exists(self, project_id: str) -> bool:
        return os.path.isfile(self.meta_path(project_id))

    # ─── CRUD ─────────────────────────────────────────────────────────
    def create_project(
        self,
        title: str,
        topic: str = "",
        objective: str = "",
        language: str = "tr",
        citation_style: Optional[str] = None,
        target_journal: Optional[str] = None,
        style_profile: Optional[str] = None,
        embedding_model: Optional[str] = None,
        project_id: Optional[str] = None,
        overwrite: bool = False,
    ) -> Dict:
        """Yeni bir makale kasası oluşturur ve iskeletini hazırlar."""
        pid = self._safe_id(
            project_id or slugify(title, fallback=f"makale-{uuid.uuid4().hex[:6]}")
        )

        if self.exists(pid) and not overwrite:
            raise FileExistsError(f"Bu kasa zaten var: {pid}")

        meta = {
            "id": pid,
            "title": (title or "").strip() or pid,
            "topic": topic or "",
            "objective": objective or "",
            "language": language or "tr",
            "citation_style": citation_style or settings.DEFAULT_CITATION_STYLE,
            "target_journal": (
                target_journal if target_journal is not None
                else settings.DEFAULT_TARGET_JOURNAL
            ),
            "style_profile": style_profile or settings.DEFAULT_STYLE_PROFILE,
            "embedding_model": embedding_model or settings.EMBEDDING_MODEL,
            "humanize_strength": settings.DEFAULT_HUMANIZE_STRENGTH,
            "voice_sample": "",
            "review_personas": settings.DEFAULT_REVIEW_PERSONAS,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }

        self._ensure_skeleton(pid)
        self.save(meta)
        self._ensure_reference_file(pid)
        self._ensure_obsidian_config(pid)
        return meta

    def ensure_project(self, project_id: str, title: Optional[str] = None) -> Dict:
        """Kasa yoksa oluşturur, varsa döndürür (varsayılan kasa için)."""
        if not self.exists(project_id):
            return self.create_project(title=title or project_id, project_id=project_id)
        return self.get_project(project_id)

    def get_project(self, project_id: str) -> Dict:
        """Kasa ayarlarını okur. Yoksa FileNotFoundError."""
        meta_path = self.meta_path(project_id)
        if not os.path.isfile(meta_path):
            raise FileNotFoundError(f"Kasa bulunamadı: {self._safe_id(project_id)}")
        with open(meta_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def update_project(self, project_id: str, **fields) -> Dict:
        """Kasa ayarlarını günceller (project.json)."""
        meta = self.get_project(project_id)
        for key, value in fields.items():
            if value is not None:
                meta[key] = value
        meta["updated_at"] = now_iso()
        self.save(meta)
        return meta

    def save(self, meta: Dict) -> Dict:
        """project.json dosyasını diske yazar."""
        pid = self._safe_id(meta.get("id", ""))
        meta["id"] = pid
        self._ensure_skeleton(pid)
        with open(self.meta_path(pid), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        return meta

    def list_projects(self) -> List[Dict]:
        """Tüm kasaları (özet bilgilerle) listeler."""
        projects: List[Dict] = []
        if not os.path.isdir(self.root):
            return projects

        for name in sorted(os.listdir(self.root)):
            meta_path = os.path.join(self.root, name, "project.json")
            if not os.path.isfile(meta_path):
                continue
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                meta.setdefault("id", name)
                meta["stats"] = self.get_stats(meta["id"])
                projects.append(meta)
            except Exception as e:
                print(f"[ProjectStore] {name} okunamadı: {e}")
        return projects

    def delete_project(self, project_id: str) -> bool:
        """Kasayı tüm içeriğiyle (kaynak, not, vektör DB) siler."""
        pid = self._safe_id(project_id)
        if pid == settings.DEFAULT_PROJECT_ID:
            raise ValueError("Varsayılan kasa silinemez.")
        directory = self.project_dir(pid)
        if not os.path.isdir(directory):
            return False
        shutil.rmtree(directory, ignore_errors=True)
        return True

    # ─── Yedekleme ve geri yükleme ───────────────────────────────────
    def backups_dir(self) -> str:
        """Proje klasörlerinden ayrı, listelemeyi etkilemeyen yedek dizini."""
        path = os.path.join(self.root, "_backups")
        os.makedirs(path, exist_ok=True)
        return path

    def create_backup(self, project_id: str) -> Dict:
        """Kasanın tamamını manifestli, taşınabilir bir ZIP arşivine alır."""
        pid = self._safe_id(project_id)
        if not self.exists(pid):
            raise FileNotFoundError(f"Kasa bulunamadı: {pid}")
        source = self.project_dir(pid)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        filename = f"{pid}-{stamp}.zip"
        path = os.path.join(self.backups_dir(), filename)
        files = []

        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for directory, _dirs, names in os.walk(source):
                for name in sorted(names):
                    full = os.path.join(directory, name)
                    if os.path.islink(full):
                        continue
                    rel = os.path.relpath(full, source).replace(os.sep, "/")
                    with open(full, "rb") as file:
                        digest = hashlib.sha256(file.read()).hexdigest()
                    archive.write(full, f"project/{rel}")
                    files.append({"path": rel, "sha256": digest, "size": os.path.getsize(full)})
            archive.writestr("backup_manifest.json", json.dumps({
                "format_version": BACKUP_FORMAT_VERSION,
                "project_id": pid,
                "created_at": now_iso(),
                "files": files,
            }, ensure_ascii=False, indent=2))

        return {
            "filename": filename,
            "path": path,
            "size": os.path.getsize(path),
            "files": len(files),
            "created_at": now_iso(),
        }

    def list_backups(self, project_id: str) -> List[Dict]:
        """Belirli kasaya ait indirilebilir yedekleri listeler."""
        pid = self._safe_id(project_id)
        prefix = f"{pid}-"
        entries = []
        for name in sorted(os.listdir(self.backups_dir()), reverse=True):
            path = os.path.join(self.backups_dir(), name)
            if name.startswith(prefix) and name.endswith(".zip") and os.path.isfile(path):
                entries.append({
                    "filename": name,
                    "size": os.path.getsize(path),
                    "modified": datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds"),
                })
        return entries

    def backup_path(self, project_id: str, filename: str) -> str:
        """Yalnızca o kasaya ait, isimle doğrulanmış yedek yolunu döndürür."""
        pid = self._safe_id(project_id)
        name = os.path.basename(filename or "")
        if name != filename or not name.startswith(f"{pid}-") or not name.endswith(".zip"):
            raise ValueError("Yedek dosyası adı geçersiz.")
        path = os.path.join(self.backups_dir(), name)
        if not os.path.isfile(path):
            raise FileNotFoundError("Yedek dosyası bulunamadı.")
        return path

    @staticmethod
    def _safe_archive_member(name: str) -> bool:
        normalized = (name or "").replace("\\", "/")
        return bool(
            normalized and not normalized.startswith("/") and not re.match(r"^[A-Za-z]:", normalized)
            and all(part not in {"", ".", ".."} for part in normalized.split("/"))
        )

    def restore_backup(self, archive_path: str, project_id: Optional[str] = None, overwrite: bool = False) -> Dict:
        """Doğrulanmış yedeği yeni veya açıkça onaylanan mevcut kasaya geri yükler."""
        if not zipfile.is_zipfile(archive_path):
            raise ValueError("Yedek dosyası geçerli bir ZIP arşivi değil.")
        with zipfile.ZipFile(archive_path, "r") as archive:
            names = archive.namelist()
            if "backup_manifest.json" not in names:
                raise ValueError("Yedek manifesti bulunamadı.")
            if any(not self._safe_archive_member(name) for name in names):
                raise ValueError("Yedek güvenli olmayan bir dosya yolu içeriyor.")
            try:
                manifest = json.loads(archive.read("backup_manifest.json"))
            except (json.JSONDecodeError, KeyError) as exc:
                raise ValueError("Yedek manifesti okunamadı.") from exc
            if manifest.get("format_version") != BACKUP_FORMAT_VERSION:
                raise ValueError("Desteklenmeyen yedek biçimi.")
            if any(not name.startswith("project/") for name in names if name != "backup_manifest.json"):
                raise ValueError("Yedek proje kök yapısı geçersiz.")
            expected = {item.get("path"): item for item in manifest.get("files", []) if item.get("path")}
            archived = {name.removeprefix("project/") for name in names if name.startswith("project/") and not name.endswith("/")}
            if set(expected) != archived:
                raise ValueError("Yedek manifestindeki dosya listesi arşivle uyuşmuyor.")
            for rel, entry in expected.items():
                digest = hashlib.sha256()
                with archive.open(f"project/{rel}") as source_file:
                    for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != entry.get("sha256"):
                    raise ValueError(f"Yedek bütünlük kontrolü başarısız: {rel}")

            target_id = self._safe_id(project_id or manifest.get("project_id") or "")
            if not target_id:
                raise ValueError("Yedek geçerli bir proje kimliği içermiyor.")
            target = self.project_dir(target_id)
            if os.path.exists(target) and not overwrite:
                raise FileExistsError("Hedef kasa zaten var; üstüne yazmak için overwrite=true gerekir.")

            staging = tempfile.mkdtemp(prefix=".restore-", dir=self.root)
            staged_project = os.path.join(staging, "project")
            try:
                for name in names:
                    if name == "backup_manifest.json" or name.endswith("/"):
                        continue
                    destination = os.path.abspath(os.path.join(staging, *name.split("/")))
                    if os.path.commonpath([staging, destination]) != os.path.abspath(staging):
                        raise ValueError("Yedek güvenli olmayan bir dosya yolu içeriyor.")
                    os.makedirs(os.path.dirname(destination), exist_ok=True)
                    with archive.open(name) as source_file, open(destination, "wb") as output_file:
                        shutil.copyfileobj(source_file, output_file)

                meta_path = os.path.join(staged_project, "project.json")
                if not os.path.isfile(meta_path):
                    raise ValueError("Yedekte project.json bulunamadı.")
                with open(meta_path, "r", encoding="utf-8") as file:
                    meta = json.load(file)
                meta["id"] = target_id
                meta["updated_at"] = now_iso()
                with open(meta_path, "w", encoding="utf-8") as file:
                    json.dump(meta, file, ensure_ascii=False, indent=2)

                if os.path.isdir(target):
                    shutil.rmtree(target)
                os.replace(staged_project, target)
                self._ensure_skeleton(target_id)
                self._ensure_reference_file(target_id)
                self._ensure_obsidian_config(target_id)
                return self.get_project(target_id)
            finally:
                shutil.rmtree(staging, ignore_errors=True)

    # ─── İstatistik ───────────────────────────────────────────────────
    def get_stats(self, project_id: str) -> Dict:
        """Kasa içeriğinin hafif istatistiği (dosya sayımı, belleğe yüklemez)."""
        base = self.project_dir(project_id)

        def count_dir(rel: str) -> int:
            path = os.path.join(base, rel)
            if not os.path.isdir(path):
                return 0
            return len([
                n for n in os.listdir(path)
                if os.path.isfile(os.path.join(path, n))
            ])

        references = 0
        ref_path = os.path.join(base, "references.json")
        if os.path.isfile(ref_path):
            try:
                with open(ref_path, "r", encoding="utf-8") as f:
                    references = len(json.load(f))
            except Exception:
                references = 0

        return {
            "sources": count_dir("sources"),
            "notes": count_dir("vault/sources"),
            "concepts": count_dir("vault/concepts"),
            "references": references,
            "versions": count_dir("drafts/versions"),
            "reviews": count_dir("reviews"),
        }

    # ─── İskelet ve Yardımcı Dosyalar ─────────────────────────────────
    def _ensure_skeleton(self, project_id: str) -> None:
        """Kasa alt klasörlerini oluşturur."""
        for rel in PROJECT_SUBDIRS:
            os.makedirs(self.sub_path(project_id, rel), exist_ok=True)

    def _ensure_reference_file(self, project_id: str) -> None:
        """references.json yoksa boş liste ile oluşturur."""
        path = self.sub_path(project_id, "references.json")
        if not os.path.isfile(path):
            with open(path, "w", encoding="utf-8") as f:
                json.dump([], f, ensure_ascii=False, indent=2)

    def _ensure_obsidian_config(self, project_id: str) -> None:
        """
        Kasayı geçerli bir Obsidian kasası yapar.
        Kullanıcı `data/projects/<id>/vault` klasörünü doğrudan Obsidian ile açabilir.
        """
        obsidian_dir = self.sub_path(project_id, "vault", ".obsidian")
        os.makedirs(obsidian_dir, exist_ok=True)
        app_json = os.path.join(obsidian_dir, "app.json")
        if not os.path.isfile(app_json):
            with open(app_json, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "alwaysUpdateLinks": True,
                        "newLinkFormat": "shortest",
                        "useMarkdownLinks": False,
                        "attachmentFolderPath": "../sources",
                    },
                    f, ensure_ascii=False, indent=2,
                )


# Singleton
project_store = ProjectStore()
