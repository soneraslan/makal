"""HTML'in çağırdığı tüm onclick/onchange handler'larının JS'te tanımlı olduğunu doğrular."""
import io
import re

html = io.open("frontend/index.html", encoding="utf-8").read()
js = (
    io.open("frontend/app.js", encoding="utf-8").read()
    + "\n" + io.open("frontend/app-workspace.js", encoding="utf-8").read()
)

handlers = sorted(set(re.findall(r"on(?:click|change)=\"([A-Za-z_][A-Za-z0-9_]*)\(?", html)))
defined = set(re.findall(r"function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", js))
defined |= set(re.findall(r"(?:const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=", js))

missing = [h for h in handlers if h not in defined]

print(f"HTML handler sayısı: {len(handlers)}")
print(f"Eksik olanlar: {missing if missing else 'YOK'}")

# JS'te tanımlı ama HTML'de hiç kullanılmayan fonksiyonlar (bilgi)
used = set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\(", js))
unused_public = sorted(
    name for name in re.findall(r"function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", js)
    if name not in handlers and name.startswith(("load", "render", "open", "save", "on"))
)
print(f"Olası kullanılmayan genel fonksiyonlar: {unused_public[:12]}")
