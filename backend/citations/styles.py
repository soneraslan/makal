"""
Referans Formatları (Citation Styles) - Dergi bazlı DETERMİNİSTİK formatlayıcı.

Bu modül bilinçli olarak LLM kullanmaz. Metindeki atıflar `[[@CiteKey]]`
jetonları ile yazılır, ardından seçilen dergi stiline göre burada
dönüştürülür. Kaynakça yalnızca `references.json` içeriğinden üretilir;
böylece uydurma (halüsinasyon) referans yapısal olarak engellenir.
"""
import re
from typing import Dict, List, Optional, Tuple

CITEKEY_TOKEN = re.compile(r"\[\[@([A-Za-z0-9çğıöşüÇĞİÖŞÜ_\-\.]+)(?:\|([^\]]+))?\]\]")


# ─── Yazar Yardımcıları ────────────────────────────────────────────────
def split_author_string(value: str) -> Tuple[str, str]:
    """
    "Krizan, D." / "D. Krizan" / "B. C. De Cooman" -> (family, given)
    """
    s = (value or "").strip().strip(",;")
    if not s:
        return "", ""

    if "," in s:
        family, _, given = s.partition(",")
        return family.strip(), given.strip()

    tokens = s.split()
    given: List[str] = []
    while tokens and (tokens[0].endswith(".") or (len(tokens[0]) <= 2 and tokens[0].isupper())):
        given.append(tokens.pop(0))
    family = " ".join(tokens).strip()
    if not family:
        family, given = s, []
    return family, " ".join(given)


def normalize_authors(ref: Dict) -> List[Dict[str, str]]:
    """Referans kaydındaki yazarları {family, given} listesine çevirir."""
    authors: List[Dict[str, str]] = []
    raw = ref.get("authors") or []
    if isinstance(raw, str):
        raw = [raw]
    for item in raw:
        if isinstance(item, dict):
            family = (item.get("family") or "").strip()
            given = (item.get("given") or "").strip()
        else:
            family, given = split_author_string(str(item))
        if family or given:
            authors.append({"family": family, "given": given})
    return authors


def initials(given: str, dotted: bool = True) -> str:
    """'B. C.' veya 'BC' biçiminde baş harfleri üretir."""
    if not given:
        return ""
    letters = [p[0].upper() for p in re.split(r"[\s\.\-]+", given) if p]
    if not letters:
        return ""
    return (" ".join(f"{l}." for l in letters) if dotted else "".join(letters))


def family_names(ref: Dict) -> List[str]:
    """Yazar soyadları listesi (boşsa 'Anonim')."""
    names = [a["family"] or a["given"] for a in normalize_authors(ref)]
    return names or ["Anonim"]


def _and_join(items: List[str], last: str = "and") -> str:
    """Listeyi doğal dilde birleştirir (son elemandan önce 'and')."""
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} {last} {items[1]}"
    return f"{', '.join(items[:-1])}, {last} {items[-1]}"


def _pages(ref: Dict, dash: str = "–") -> str:
    """Sayfa aralığını normalize eder (342-350 -> 342–350)."""
    pages = str(ref.get("pages") or "").strip()
    if not pages:
        return ""
    return re.sub(r"\s*[-–]\s*", dash, pages)


def _doi_tail(ref: Dict, prefix: str = "https://doi.org/") -> str:
    """DOI varsa URL biçiminde döndürür."""
    doi = str(ref.get("doi") or "").strip()
    if doi:
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.I)
        return f"{prefix}{doi}"
    return str(ref.get("url") or "").strip()


def _year(ref: Dict) -> str:
    return str(ref.get("year") or "t.y.").strip()


def _title(ref: Dict) -> str:
    return str(ref.get("title") or "Başlıksız").strip().rstrip(".")


def _source(ref: Dict) -> str:
    """Dergi / konferans / yayınevi adı."""
    return str(
        ref.get("journal") or ref.get("conference") or ref.get("publisher")
        or ref.get("school") or ""
    ).strip()


def _vol_issue(ref: Dict) -> Tuple[str, str]:
    return str(ref.get("volume") or "").strip(), str(ref.get("issue") or "").strip()


# ─── Satır İçi (In-text) Atıflar ───────────────────────────────────────
def _locator_apa(locator: str) -> str:
    """'345' ya da 'p. 345' -> 'p. 345' / 'pp. 345–350'"""
    if not locator:
        return ""
    loc = locator.strip()
    if re.match(r"^(p|pp|s|ss|para|par|§)\.?\s*[\d\-–]", loc, re.I):
        return loc
    if re.search(r"[-–]\s*\d", loc):
        return f"pp. {loc}"
    return f"p. {loc}"


def _inline_author_date(ref: Dict, and_word: str = "&") -> str:
    """(Krizan & De Cooman, 2015) temel biçimi."""
    fams = family_names(ref)
    if len(fams) == 1:
        authors = fams[0]
    elif len(fams) == 2:
        authors = f"{fams[0]} {and_word} {fams[1]}"
    else:
        authors = f"{fams[0]} et al."
    return f"{authors}, {_year(ref)}"


def _inline_numeric(style_bracket: str, index: Optional[int], locator: str) -> str:
    """Sayısal stiller için ortak atıf üretici ([3], (3), [^3])."""
    num = index if index is not None else "?"
    if style_bracket == "square":
        return f"[{num}, {_locator_apa(locator)}]" if locator else f"[{num}]"
    if style_bracket == "paren":
        return f"({num}, {_locator_apa(locator)})" if locator else f"({num})"
    return f"[^{num}]"


def _inline_ieee(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("square", index, locator)


def _inline_elsevier(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("square", index, locator)


def _inline_springer(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("square", index, locator)


def _inline_acs(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("paren", index, locator)


def _inline_aip(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("square", index, locator)


def _inline_isij(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("square", index, locator)


def _inline_vancouver(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("paren", index, locator)


def _inline_nature(ref: Dict, index: Optional[int], locator: str = "") -> str:
    """Nature'ın köşeli parantezsiz, sıralı üstsimge atıf biçimi."""
    superscript = str(index if index is not None else "?").translate(
        str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")
    )
    if locator:
        # Nature ana metinde makale sayfası istemez; kullanıcı açık konum
        # verirse, numarayı kaybetmeden okunabilir bir parantezde koruruz.
        return f"{superscript} ({_locator_apa(locator)})"
    return superscript


def _inline_science_partner(ref: Dict, index: Optional[int], locator: str = "") -> str:
    """Science Partner Journals'ın sıralı köşeli parantez atfı."""
    return _inline_numeric("square", index, locator)


def _inline_plos(ref: Dict, index: Optional[int], locator: str = "") -> str:
    """PLOS'un sıralı köşeli parantez atfı."""
    return _inline_numeric("square", index, locator)


def _inline_chicago_nb(ref: Dict, index: Optional[int], locator: str = "") -> str:
    return _inline_numeric("note", index, locator)


def _inline_apa7(ref: Dict, index: Optional[int], locator: str = "") -> str:
    base = _inline_author_date(ref, and_word="&")
    loc = _locator_apa(locator)
    return f"({base}, {loc})" if loc else f"({base})"


def _inline_harvard(ref: Dict, index: Optional[int], locator: str = "") -> str:
    base = _inline_author_date(ref, and_word="and")
    loc = _locator_apa(locator)
    return f"({base}, {loc})" if loc else f"({base})"


def _inline_chicago_ad(ref: Dict, index: Optional[int], locator: str = "") -> str:
    base = _inline_author_date(ref, and_word="and")
    loc = str(locator or "").strip()
    return f"({base}, {loc})" if loc else f"({base})"


def _inline_mla9(ref: Dict, index: Optional[int], locator: str = "") -> str:
    fams = family_names(ref)
    if len(fams) == 1:
        authors = fams[0]
    elif len(fams) == 2:
        authors = f"{fams[0]} and {fams[1]}"
    else:
        authors = f"{fams[0]} et al."
    loc = str(locator or "").strip()
    return f"({authors} {loc})" if loc else f"({authors})"


def _inline_tridizin(ref: Dict, index: Optional[int], locator: str = "") -> str:
    """Türkçe dergiler (TR Dizin) - yazar-tarih, sayfa için 's.'."""
    fams = family_names(ref)
    if len(fams) == 1:
        authors = fams[0]
    elif len(fams) == 2:
        authors = f"{fams[0]} ve {fams[1]}"
    else:
        authors = f"{fams[0]} vd."
    loc = str(locator or "").strip()
    if loc and not loc.lower().startswith("s"):
        loc = f"s. {loc}"
    base = f"{authors}, {_year(ref)}"
    return f"({base}, {loc})" if loc else f"({base})"


# ─── Yazar Biçimleyiciler (Kaynakça için) ──────────────────────────────
def _ini_compact(given: str) -> str:
    """'B. C.' -> 'B.C.' (Elsevier / Harvard biçimi)."""
    letters = [p[0].upper() for p in re.split(r"[\s\.\-]+", given) if p]
    return "".join(f"{l}." for l in letters)


def _auth_initials_first(ref: Dict, compact: bool = False) -> List[str]:
    """'D. Krizan' / 'B.C. De Cooman' biçimi."""
    out = []
    for a in normalize_authors(ref):
        ini = _ini_compact(a["given"]) if compact else initials(a["given"])
        out.append(f"{ini} {a['family']}".strip() if ini else a["family"])
    return out


def _auth_family_first(ref: Dict, compact: bool = False, limit: int = 20) -> List[str]:
    """'Krizan, D.' / 'De Cooman, B.C.' biçimi."""
    out = []
    for a in normalize_authors(ref)[:limit]:
        ini = _ini_compact(a["given"]) if compact else initials(a["given"])
        out.append(f"{a['family']}, {ini}".strip().rstrip(",") if ini else a["family"])
    return out


# ─── Kaynakça Girdileri (Bibliography) ─────────────────────────────────
def _bib_ieee(ref: Dict, index: Optional[int]) -> str:
    authors = _and_join(_auth_initials_first(ref), "and")
    line = f'[{index}] {authors}, "{_title(ref)},"'
    if _source(ref):
        line += f" {_source(ref)},"
    vol, iss = _vol_issue(ref)
    if vol:
        line += f" vol. {vol},"
    if iss:
        line += f" no. {iss},"
    if _pages(ref):
        line += f" pp. {_pages(ref)},"
    line += f" {_year(ref)}"
    clean_doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", str(ref.get("doi") or "").strip(), flags=re.I)
    if clean_doi:
        line += f", doi: {clean_doi}"
    return line.rstrip(",") + "."


def _bib_elsevier(ref: Dict, index: Optional[int]) -> str:
    authors = ", ".join(_auth_initials_first(ref, compact=True))
    line = f"[{index}] {authors}, {_title(ref)}"
    source = _source(ref)
    vol, iss = _vol_issue(ref)
    if source:
        line += f", {source}"
    if vol:
        line += f" {vol}"
    if iss:
        line += f"({iss})"
    line += f" ({_year(ref)})"
    if _pages(ref):
        line += f" {_pages(ref)}"
    line += "."
    extra = _doi_tail(ref)
    return f"{line} {extra}" if extra else line


def _bib_springer(ref: Dict, index: Optional[int]) -> str:
    authors = ", ".join(_auth_family_first(ref, compact=True))
    line = f"[{index}] {authors}: {_title(ref)}."
    source = _source(ref)
    vol, iss = _vol_issue(ref)
    if source:
        line += f" {source}"
    if vol:
        line += f" {vol}"
    if iss:
        line += f"({iss})"
    if _pages(ref):
        line += f", {_pages(ref)}"
    line += f" ({_year(ref)})."
    extra = _doi_tail(ref)
    return f"{line} {extra}" if extra else line


def _bib_acs(ref: Dict, index: Optional[int]) -> str:
    authors = "; ".join(_auth_family_first(ref))
    line = f"({index}) {authors} {_title(ref)}."
    source = _source(ref)
    vol, iss = _vol_issue(ref)
    if source:
        line += f" {source}"
    line += f" {_year(ref)}"
    if vol:
        line += f", {vol}"
    if iss:
        line += f" ({iss})"
    if _pages(ref):
        line += f", {_pages(ref)}"
    return line + "."


def _bib_aip(ref: Dict, index: Optional[int]) -> str:
    authors = _and_join(_auth_initials_first(ref), "and")
    line = f'[{index}] {authors}, "{_title(ref)},"'
    if _source(ref):
        line += f" {_source(ref)}"
    vol, _ = _vol_issue(ref)
    if vol:
        line += f" {vol},"
    if _pages(ref):
        line += f" {_pages(ref)}"
    return f"{line} ({_year(ref)})."


def _bib_isij(ref: Dict, index: Optional[int]) -> str:
    authors = _and_join(_auth_initials_first(ref), "and")
    line = f'[{index}] {authors}: "{_title(ref)}"'
    if _source(ref):
        line += f", {_source(ref)}"
    vol, _ = _vol_issue(ref)
    if vol:
        line += f", {vol}"
    line += f" ({_year(ref)})"
    if _pages(ref):
        line += f", {_pages(ref)}"
    return line + "."


def _bib_vancouver(ref: Dict, index: Optional[int]) -> str:
    auths = normalize_authors(ref)
    parts = [
        f"{a['family']} {initials(a['given'], dotted=False)}".strip()
        for a in auths[:6]
    ]
    authors = ", ".join(parts)
    if len(auths) > 6:
        authors += ", et al"
    line = f"{index}. {authors}. {_title(ref)}."
    if _source(ref):
        line += f" {_source(ref)}."
    vol, iss = _vol_issue(ref)
    line += f" {_year(ref)}"
    if vol:
        line += f";{vol}"
    if iss:
        line += f"({iss})"
    if _pages(ref):
        line += f":{_pages(ref, dash='-')}"
    return line + "."


def _bib_nature(ref: Dict, index: Optional[int]) -> str:
    """Nature'ın güncel ana dergi referans kılavuzundaki makale biçimi."""
    all_authors = normalize_authors(ref)
    listed = _auth_family_first(ref, limit=5)
    if len(all_authors) > 5:
        author_str = f"{listed[0]} et al."
    elif len(listed) == 1:
        author_str = listed[0]
    elif len(listed) == 2:
        author_str = f"{listed[0]} & {listed[1]}"
    else:
        author_str = ", ".join(listed[:-1]) + f" & {listed[-1]}"

    line = f"{index}. {author_str} {_title(ref)}."
    source = _source(ref)
    vol, _ = _vol_issue(ref)
    if source:
        line += f" {source}"
    if vol:
        line += f" **{vol}**"
        if _pages(ref):
            line += f", {_pages(ref, dash='-')}"
        line += f" ({_year(ref)})."
    elif source:
        line += f" ({_year(ref)})."
    else:
        line += f" ({_year(ref)})."

    # Nature, çevrimiçi/yalnız DOI'li kayıtlar için DOI/URL kullanımını ister.
    if not _pages(ref):
        extra = _doi_tail(ref)
        if extra:
            line += f" {extra}"
    return line


def _bib_science_partner(ref: Dict, index: Optional[int]) -> str:
    """Science Partner Journals yazar kılavuzundaki süreli yayın biçimi.

    Kılavuz, 11 ve üzeri yazarlı makalelerde ilk on yazardan sonra ``et al.``
    kullanılmasını; DOI varsa kaynakçaya eklenmesini ister.
    """
    auths = normalize_authors(ref)
    listed = [
        f"{author['family']} {initials(author['given'], dotted=False)}".strip()
        for author in auths[:10]
    ]
    authors = ", ".join(listed)
    if len(auths) > 10:
        authors += ", et al."

    line = f"[{index}] {authors}. {_title(ref)}."
    source = _source(ref)
    if source:
        line += f" {source}."
    line += f" {_year(ref)}"
    vol, iss = _vol_issue(ref)
    if vol:
        line += f";{vol}"
    if iss:
        line += f"({iss})"
    if _pages(ref):
        line += f":{_pages(ref, dash='-')}"
    line += "."
    extra = _doi_tail(ref)
    return f"{line} {extra}" if extra else line


def _bib_plos(ref: Dict, index: Optional[int]) -> str:
    """PLOS ONE'ın ICMJE/Vancouver temelli makale kaynakça biçimi."""
    auths = normalize_authors(ref)
    listed = [
        f"{author['family']} {initials(author['given'], dotted=False)}".strip()
        for author in auths[:6]
    ]
    authors = ", ".join(listed)
    if len(auths) > 6:
        authors += ", et al."

    line = f"{index}. {authors}. {_title(ref)}."
    source = _source(ref)
    if source:
        line += f" {source}."
    line += f" {_year(ref)}"
    vol, iss = _vol_issue(ref)
    if vol:
        line += f";{vol}"
    if iss:
        line += f"({iss})"
    if _pages(ref):
        line += f": {_pages(ref, dash='-')}"
    line += "."
    doi = str(ref.get("doi") or "").strip()
    return f"{line} doi: {doi}." if doi else line


def _bib_apa7(ref: Dict, index: Optional[int]) -> str:
    authors = _auth_family_first(ref)
    if len(authors) == 1:
        author_str = authors[0]
    elif len(authors) <= 20:
        author_str = ", ".join(authors[:-1]) + ", & " + authors[-1]
    else:
        author_str = ", ".join(authors[:19]) + ", ... " + authors[-1]
    line = f"{author_str} ({_year(ref)}). {_title(ref)}."
    vol, iss = _vol_issue(ref)
    if _source(ref):
        line += f" {_source(ref)}"
    if vol:
        line += f", {vol}"
    if iss:
        line += f"({iss})"
    if _pages(ref):
        line += f", {_pages(ref)}"
    line += "."
    extra = _doi_tail(ref)
    return f"{line} {extra}" if extra else line


def _bib_chicago_ad(ref: Dict, index: Optional[int]) -> str:
    authors = _auth_family_first(ref)
    if len(authors) == 1:
        author_str = authors[0]
    elif len(authors) <= 10:
        author_str = ", ".join(authors[:-1]) + ", and " + authors[-1]
    else:
        author_str = authors[0] + " et al."
    line = f'{author_str}. {_year(ref)}. "{_title(ref)}."'
    vol, iss = _vol_issue(ref)
    if _source(ref):
        line += f" {_source(ref)}"
    if vol:
        line += f" {vol}"
    if iss:
        line += f" ({iss})"
    if _pages(ref):
        line += f": {_pages(ref)}"
    line += "."
    extra = _doi_tail(ref)
    return f"{line} {extra}" if extra else line


def _bib_chicago_nb(ref: Dict, index: Optional[int]) -> str:
    authors = _and_join(_auth_initials_first(ref), "and")
    line = f'{index}. {authors}, "{_title(ref)},"'
    vol, iss = _vol_issue(ref)
    if _source(ref):
        line += f" {_source(ref)}"
    if vol:
        line += f" {vol}"
    if iss:
        line += f", no. {iss}"
    if _pages(ref):
        line += f" ({_year(ref)}): {_pages(ref)}"
    else:
        line += f" ({_year(ref)})"
    line += "."
    extra = _doi_tail(ref)
    return f"{line} {extra}" if extra else line


def _bib_harvard(ref: Dict, index: Optional[int]) -> str:
    authors = _auth_family_first(ref, compact=True)
    if len(authors) == 1:
        author_str = authors[0]
    elif len(authors) == 2:
        author_str = f"{authors[0]} and {authors[1]}"
    else:
        author_str = ", ".join(authors[:-1]) + " and " + authors[-1]
    vol, iss = _vol_issue(ref)
    line = f"{author_str} ({_year(ref)}) '{_title(ref)}'"
    if _source(ref):
        line += f", {_source(ref)}"
    if vol:
        line += f", {vol}"
    if iss:
        line += f"({iss})"
    if _pages(ref):
        line += f", pp. {_pages(ref)}"
    return line + "."


def _bib_mla9(ref: Dict, index: Optional[int]) -> str:
    authors = _auth_initials_first(ref)
    if len(authors) == 1:
        author_str = _auth_family_first(ref)[0]
    elif len(authors) == 2:
        author_str = f"{_auth_family_first(ref)[0]}, and {authors[1]}"
    else:
        author_str = _auth_family_first(ref)[0] + ", et al."
    vol, iss = _vol_issue(ref)
    line = f'{author_str.rstrip(".")}. "{_title(ref)}."'
    if _source(ref):
        line += f" {_source(ref)},"
    if vol:
        line += f" vol. {vol},"
    if iss:
        line += f" no. {iss},"
    line += f" {_year(ref)}"
    if _pages(ref):
        line += f", pp. {_pages(ref)}"
    return line + "."


def _bib_tridizin(ref: Dict, index: Optional[int]) -> str:
    authors = _auth_family_first(ref)
    if len(authors) == 1:
        author_str = authors[0]
    elif len(authors) == 2:
        author_str = f"{authors[0]} ve {authors[1]}"
    else:
        author_str = ", ".join(authors[:-1]) + f" ve {authors[-1]}"
    vol, iss = _vol_issue(ref)
    line = f"{author_str} ({_year(ref)}). {_title(ref)}."
    if _source(ref):
        line += f" {_source(ref)}"
    if vol:
        line += f", {vol}"
    if iss:
        line += f"({iss})"
    if _pages(ref):
        line += f", {_pages(ref, dash='-')}"
    line += "."
    extra = _doi_tail(ref)
    return f"{line} {extra}" if extra else line


# ─── Stil Kayıt Defteri ────────────────────────────────────────────────
# mode: numeric (numaralı) | author_date (yazar-tarih) | note (dipnot)
# field: bu stili kullanan dergi/alan örnekleri (kullanıcı seçimine rehber)
CITATION_STYLES: Dict[str, Dict] = {
    "ieee": {
        "label": "IEEE",
        "mode": "numeric",
        "field": "Mühendislik, malzeme, elektrik-elektronik, bilgisayar (IEEE dergileri)",
        "inline": _inline_ieee, "bib": _bib_ieee,
    },
    "elsevier_num": {
        "label": "Elsevier (Numaralı)",
        "mode": "numeric",
        "field": "Materials Science & Engineering A, Acta Materialia, Materials Today, J. Alloys Compd.",
        "inline": _inline_elsevier, "bib": _bib_elsevier,
    },
    "springer_basic": {
        "label": "Springer (Basic)",
        "mode": "numeric",
        "field": "Journal of Materials Science, Metall. Mater. Trans. A, Springer dergileri",
        "inline": _inline_springer, "bib": _bib_springer,
    },
    "isij": {
        "label": "ISIJ International",
        "mode": "numeric",
        "field": "ISIJ International, Tetsu-to-Hagané (demir-çelik dergileri)",
        "inline": _inline_isij, "bib": _bib_isij,
    },
    "aip": {
        "label": "AIP (American Institute of Physics)",
        "mode": "numeric",
        "field": "Journal of Applied Physics, Applied Physics Letters, AIP dergileri",
        "inline": _inline_aip, "bib": _bib_aip,
    },
    "vancouver": {
        "label": "Vancouver",
        "mode": "numeric",
        "field": "Tıp, sağlık bilimleri, biyomedikal dergileri",
        "inline": _inline_vancouver, "bib": _bib_vancouver,
    },
    "nature": {
        "label": "Nature",
        "mode": "numeric",
        "field": "Nature, Nature Communications ve Nature Portfolio'nun standart Nature referans biçimini kullanan dergiler",
        "inline": _inline_nature, "bib": _bib_nature,
    },
    "science_partner": {
        "label": "Science Partner Journals",
        "mode": "numeric",
        "field": "Science Partner Journals (Research, Ultrafast Science vb.); özel dergi kılavuzu önceliklidir",
        "inline": _inline_science_partner, "bib": _bib_science_partner,
    },
    "plos": {
        "label": "PLOS",
        "mode": "numeric",
        "field": "PLOS ONE ve ICMJE/Vancouver tabanlı PLOS dergileri; dergiye özel kılavuz önceliklidir",
        "inline": _inline_plos, "bib": _bib_plos,
    },
    "acs": {
        "label": "ACS",
        "mode": "numeric",
        "field": "American Chemical Society dergileri",
        "inline": _inline_acs, "bib": _bib_acs,
    },
    "apa7": {
        "label": "APA 7",
        "mode": "author_date",
        "field": "Psikoloji, eğitim, sosyal bilimler",
        "inline": _inline_apa7, "bib": _bib_apa7,
    },
    "harvard": {
        "label": "Harvard",
        "mode": "author_date",
        "field": "Genel bilimsel dergiler, İngiliz üniversite yayınları",
        "inline": _inline_harvard, "bib": _bib_harvard,
    },
    "chicago_author_date": {
        "label": "Chicago (Yazar-Tarih)",
        "mode": "author_date",
        "field": "Sosyal bilimler, tarih dergileri",
        "inline": _inline_chicago_ad, "bib": _bib_chicago_ad,
    },
    "chicago_notes": {
        "label": "Chicago (Dipnot)",
        "mode": "note",
        "field": "Tarih, edebiyat, kültür dergileri",
        "inline": _inline_chicago_nb, "bib": _bib_chicago_nb,
    },
    "mla9": {
        "label": "MLA 9",
        "mode": "author_date",
        "field": "Dil, edebiyat, beşeri bilimler",
        "inline": _inline_mla9, "bib": _bib_mla9,
    },
    "tridizin": {
        "label": "TR Dizin (Türkçe Dergiler)",
        "mode": "author_date",
        "field": "Türkiye'de yayımlanan hakemli dergiler (TÜBİTAK, üniversite dergileri)",
        "inline": _inline_tridizin, "bib": _bib_tridizin,
    },
}

DEFAULT_STYLE_KEY = "ieee"


def list_styles() -> List[Dict]:
    """Kullanıcıya sunulacak stil listesi (SELECT kutusu için)."""
    return [
        {"key": key, "label": cfg["label"], "mode": cfg["mode"], "field": cfg["field"]}
        for key, cfg in CITATION_STYLES.items()
    ]


def get_style(style_key: Optional[str]) -> Tuple[str, Dict]:
    """Stil anahtarını doğrular; bilinmeyense varsayılana düşer."""
    key = (style_key or "").strip().lower()
    if key in CITATION_STYLES:
        return key, CITATION_STYLES[key]
    return DEFAULT_STYLE_KEY, CITATION_STYLES[DEFAULT_STYLE_KEY]


def is_numbered(style_key: Optional[str]) -> bool:
    """Stil numaralı mı (IEEE/Vancouver) yoksa yazar-tarih mi?"""
    _, cfg = get_style(style_key)
    return cfg["mode"] in ("numeric", "note")


# ─── Genel Arayüz ──────────────────────────────────────────────────────
def format_inline(
    style_key: Optional[str],
    ref: Dict,
    index: Optional[int] = None,
    locator: str = "",
) -> str:
    """Tek bir kaynağın satır içi atıf metnini üretir."""
    _, cfg = get_style(style_key)
    return cfg["inline"](ref, index, locator)


def _author_sort_key(ref: Dict) -> Tuple[str, str, str]:
    fams = family_names(ref)
    return (fams[0].lower(), _year(ref), _title(ref).lower())


def bibliography_entries(
    style_key: Optional[str],
    refs: List[Dict],
    index_map: Optional[Dict[str, int]] = None,
    only_keys: Optional[List[str]] = None,
) -> List[Dict]:
    """
    Kaynakça girdilerini stil kurallarına göre sıralar.
    Numaralı stiller atıf sırasına, yazar-tarih stilleri alfabetik sıraya göre.
    """
    _, cfg = get_style(style_key)
    index_map = index_map or {}
    allowed = set(only_keys) if only_keys else None
    selected = [r for r in refs if r.get("citekey") and (allowed is None or r["citekey"] in allowed)]

    if cfg["mode"] in ("numeric", "note"):
        ordered = sorted(selected, key=lambda r: index_map.get(r["citekey"], 10 ** 6))
    else:
        ordered = sorted(selected, key=_author_sort_key)

    entries: List[Dict] = []
    for i, ref in enumerate(ordered, 1):
        idx = index_map.get(ref["citekey"], i) if index_map else i
        entries.append({
            "citekey": ref["citekey"],
            "index": idx,
            "text": cfg["bib"](ref, idx),
        })
    return entries


def format_bibliography(
    style_key: Optional[str],
    refs: List[Dict],
    index_map: Optional[Dict[str, int]] = None,
    only_keys: Optional[List[str]] = None,
) -> str:
    """Kaynakça bölümünü düz metin olarak üretir."""
    return "\n".join(
        e["text"] for e in bibliography_entries(style_key, refs, index_map, only_keys)
    )


def resolve_citations(
    text: str,
    style_key: Optional[str],
    refs: List[Dict],
    include_all_references: bool = False,
) -> Dict:
    """
    Metindeki `[[@CiteKey]]` (isteğe bağlı `[[@CiteKey|p. 345]]`) jetonlarını
    seçilen stile göre gerçek atıflara dönüştürür ve kaynakçayı üretir.

    Bilinmeyen jetonlar metinde olduğu gibi bırakılır ve raporlanır;
    böylece uydurma kaynağa sessizce izin verilmez.
    """
    key, cfg = get_style(style_key)
    text = text or ""
    refs = refs or []
    by_key = {r["citekey"]: r for r in refs if r.get("citekey")}

    matches = list(CITEKEY_TOKEN.finditer(text))

    ordered_keys: List[str] = []
    for m in matches:
        ck = m.group(1)
        if ck in by_key and ck not in ordered_keys:
            ordered_keys.append(ck)

    numbered = cfg["mode"] in ("numeric", "note")
    index_map: Dict[str, int] = {}
    if numbered:
        index_map = {ck: i for i, ck in enumerate(ordered_keys, 1)}

    def _repl(match: "re.Match") -> str:
        ck = match.group(1)
        locator = (match.group(2) or "").strip()
        ref = by_key.get(ck)
        if not ref:
            return match.group(0)  # bilinmeyen jeton görünür kalsın
        return cfg["inline"](ref, index_map.get(ck), locator)

    body = CITEKEY_TOKEN.sub(_repl, text)
    unknown = sorted({m.group(1) for m in matches if m.group(1) not in by_key})
    unused = [r["citekey"] for r in refs if r.get("citekey") and r["citekey"] not in ordered_keys]

    only_keys = None if include_all_references else ordered_keys
    entries = bibliography_entries(key, refs, index_map, only_keys)

    return {
        "style": key,
        "style_label": cfg["label"],
        "mode": cfg["mode"],
        "numbered": numbered,
        "body": body,
        "bibliography": "\n".join(e["text"] for e in entries),
        "entries": entries,
        "index_map": index_map,
        "used_citekeys": ordered_keys,
        "unused_citekeys": unused,
        "unknown_citekeys": unknown,
        "token_count": len(matches),
    }
