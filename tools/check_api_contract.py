"""Frontend'in çağırdığı API yollarının backend'de tanımlı olduğunu doğrular.

Not: FastAPI 0.141 + Starlette 1.x'te `app.routes` iç içe router yapılarını
düzleştirmez; bu yüzden rota toplama işlemi özyinelemeli yapılır.
"""
import io
import re
import sys

sys.path.insert(0, ".")

from app import app  # noqa: E402


def collect_paths(app_instance):
    """
    Uygulamadaki API yollarını toplar.

    FastAPI 0.141 + Starlette 1.x'te dahil edilen router'lar `app.routes`
    içinde düzleştirilmediği için OpenAPI şeması kullanılır.
    """
    schema = app_instance.openapi()
    return list(schema.get("paths", {}).keys())


js = (
    io.open("frontend/app.js", encoding="utf-8").read()
    + "\n" + io.open("frontend/app-workspace.js", encoding="utf-8").read()
)

raw = set(re.findall(r"[\"'`](/api/[^\"'`\s]*)[\"'`]", js))
paths = set()
for item in raw:
    path = re.sub(r"\$\{[^}]*\}", "{p}", item).split("?")[0]
    paths.add(path)

# `deleteVaultItem` seçimine göre iki literal alt yol üretir. Basit regex
# değişkenin değerini çıkaramaz; burada olası yolları açıkça sözleşmeye dahil
# ederek hem yanlış negatifleri hem de gerçek rota kaybını görünür kılarız.
DYNAMIC_PATH_ALIASES = {
    "/api/projects/{p}/{p}": {
        "/api/projects/{p}/vault/note",
        "/api/projects/{p}/vault/source-note",
    },
}
expanded_paths = set()
for path in paths:
    expanded_paths.update(DYNAMIC_PATH_ALIASES.get(path, {path}))

backend = set()
for path in collect_paths(app):
    if path.startswith("/api"):
        backend.add(re.sub(r"\{[^}]+\}", "{p}", path))

missing = sorted(p for p in expanded_paths if p not in backend)

print(f"Frontend yol sayisi: {len(expanded_paths)}")
print(f"Backend rota sayisi: {len(backend)}")
print(f"Backend'de BULUNMAYAN yollar: {missing if missing else 'YOK'}")
if missing:
    sys.exit(1)
