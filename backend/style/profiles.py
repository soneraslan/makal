"""
İnsansı Yazım Profilleri ve AI İzleri Sözlüğü.

Burada tanımlı kalıplar, LLM çıktılarında en sık görülen yapay yazım
izlerini işaretler. Dedektör bu kalıpları kullanır; insansılaştırıcı ise
deterministik düzeltme tablosunu uygular.
"""
from typing import Dict, List

# ─── Stil Profilleri ──────────────────────────────────────────────────
STYLE_PROFILES: Dict[str, Dict] = {
    "technical_engineering": {
        "label": "Mühendislik / Malzeme Bilimi (teknik dergi)",
        "description": "Ölçülü, kanıta dayalı teknik anlatım; MSEA / Acta Materialia üslubu.",
        "allow_first_person": False,
        "burstiness_target": 0.45,
        "connective_max_per_100w": 3.0,
        "prompt": (
            "Write like an experienced materials science and metallurgy researcher. "
            "Keep the register technical and measured, as in journals such as Materials Science "
            "and Engineering: A or Acta Materialia. Prefer concrete mechanisms, measured values, "
            "and process parameters over generic statements. Mix short declarative sentences with "
            "longer analytical ones; avoid a uniform rhythm. Do not use marketing adjectives. "
            "Do not start consecutive sentences with the same connective. "
            "Never use the phrases: delve, moreover, furthermore, it is important to note, "
            "plays a crucial role, in conclusion, testament to, shed light on, groundbreaking."
        ),
    },
    "formal_scholar": {
        "label": "Genel Akademik (klasik bilimsel)",
        "description": "Klasik akademik register; dengeli cümle uzunlukları.",
        "allow_first_person": False,
        "burstiness_target": 0.4,
        "connective_max_per_100w": 3.5,
        "prompt": (
            "Write in a classical scholarly register: precise, restrained, and evidence-oriented. "
            "Vary sentence length deliberately and keep transitions implicit where the logic is clear. "
            "Never use the phrases: delve, moreover, furthermore, it is important to note, "
            "in conclusion, testament to, shed light on, groundbreaking."
        ),
    },
    "thesis_tr": {
        "label": "Türkçe Lisansüstü Tez",
        "description": "Türkçe tez diline uygun, edilgen-ölçülü anlatım.",
        "allow_first_person": True,
        "burstiness_target": 0.45,
        "connective_max_per_100w": 3.0,
        "prompt": (
            "Write in Turkish graduate-level academic prose. Use a measured, impersonal tone; "
            "impersonal passive constructions characteristic of Turkish theses are appropriate. "
            "Keep terminology consistent with Turkish metallurgy literature. "
            "Never use empty formulas such as 'onemle belirtmek gerekir ki', "
            "'dikkat cekicidir ki', 'sonuc olarak', 'kapsamli bir sekilde ele alinmistir', "
            "'kritik bir rol oynamaktadir'. Vary sentence length."
        ),
    },
    "journalistic_academic": {
        "label": "Akademik Ama Akıcı (derleme)",
        "description": "Derleme ve yorum yazıları için daha akıcı üslup.",
        "allow_first_person": True,
        "burstiness_target": 0.5,
        "connective_max_per_100w": 3.0,
        "prompt": (
            "Write accessible but still academic prose suitable for a review article. "
            "Vary rhythm strongly, allow occasional first-person plural, keep claims hedged and "
            "evidence-bound. Avoid AI cliches (delve, moreover, furthermore, in conclusion, "
            "plays a crucial role, testament to)."
        ),
    },
}

DEFAULT_STYLE_PROFILE = "technical_engineering"

# ─── AI İzi Kalıpları (regex, kategori, ağırlık) ──────────────────────
AI_TELL_PATTERNS: List[Dict] = [
    {"pattern": r"\bdelv(?:e|es|ing)\b", "category": "lexical", "weight": 4,
     "suggestion": "'delve' yerine 'examine' veya 'investigate' kullanın."},
    {"pattern": r"\btestament to\b", "category": "lexical", "weight": 5,
     "suggestion": "Klişe ifadeyi somut bir kanıt cümlesiyle değiştirin."},
    {"pattern": r"\b(?:tapestry|realm|landscape) of\b", "category": "lexical", "weight": 5,
     "suggestion": "Mecazi dolgu ifadesini kaldırın."},
    {"pattern": r"\bshed(?:s|ding)? light on\b", "category": "lexical", "weight": 4,
     "suggestion": "Yerine 'clarify' veya 'elucidate' kullanın."},
    {"pattern": r"\bunlock(?:ing)? the potential\b", "category": "lexical", "weight": 5,
     "suggestion": "Pazarlama dilini kaldırın."},
    {"pattern": r"\bgame[- ]chang(?:er|ing)\b", "category": "lexical", "weight": 5,
     "suggestion": "Abartılı ifadeyi ölçülü hale getirin."},
    {"pattern": r"\bgroundbreaking\b", "category": "lexical", "weight": 4,
     "suggestion": "Katkıyı somut biçimde tanımlayın."},
    {"pattern": r"\brapidly evolving\b", "category": "lexical", "weight": 4,
     "suggestion": "Belirsiz zaman ifadesini somutlaştırın."},
    {"pattern": r"\bMoreover,", "category": "connective", "weight": 3,
     "suggestion": "'Moreover' bağlacını silip mantıksal geçişi içerikle kurun."},
    {"pattern": r"\bFurthermore,", "category": "connective", "weight": 3,
     "suggestion": "'Furthermore' bağlacını tamamen kaldırın."},
    {"pattern": r"\bIt is (?:important|worth|crucial|notable) to note\b", "category": "boilerplate",
     "weight": 5, "suggestion": "Dolgu şablonunu silin; bilgiyi doğrudan yazın."},
    {"pattern": r"\bIn conclusion\b|\bTo sum up\b|\bIn summary\b", "category": "boilerplate",
     "weight": 3, "suggestion": "Kapanış kalıbı yerine doğrudan sonucu ifade edin."},
    {"pattern": r"\bplays? an? (?:crucial|vital|significant|key|pivotal) role\b",
     "category": "boilerplate", "weight": 5,
     "suggestion": "Yerine 'is central to' veya 'controls' gibi somut yüklem kullanın."},
    {"pattern": r"\bnot only\b[^.]{0,60}\bbut also\b", "category": "structural", "weight": 3,
     "suggestion": "'not only ... but also' kalıbını sadeleştirin."},
    {"pattern": r"\ba (?:comprehensive|holistic) understanding\b", "category": "boilerplate",
     "weight": 4, "suggestion": "Somut bir amaca çevirin."},
    {"pattern": r"\bIn today'?s\b", "category": "boilerplate", "weight": 5,
     "suggestion": "Zaman girişini kaldırın."},

    # ── Türkçe kalıplar ──────────────────────────────────────────────
    {"pattern": r"önemle belirtmek gerekir ki", "label": "önemle belirtmek gerekir ki",
     "category": "boilerplate", "weight": 5,
     "suggestion": "Şablon girişi silin, bilgiyi doğrudan yazın."},
    {"pattern": r"dikkat çekicidir ki", "label": "dikkat çekicidir ki",
     "category": "boilerplate", "weight": 5, "suggestion": "Şablon girişi silin."},
    {"pattern": r"sonuç olarak", "label": "sonuç olarak", "category": "boilerplate",
     "weight": 3, "suggestion": "Zorunluysa 'Bu doğrultuda' tercih edin; aksi halde silin."},
    {"pattern": r"özetle", "label": "özetle", "category": "boilerplate", "weight": 3,
     "suggestion": "Özet bağlacını silin."},
    {"pattern": r"genel olarak değerlendirildiğinde", "label": "genel olarak değerlendirildiğinde",
     "category": "boilerplate", "weight": 4, "suggestion": "Dolgu ifadesini kaldırın."},
    {"pattern": r"(?:büyük|hayati|kritik) önem taşımaktadır", "label": "önem taşımaktadır",
     "category": "boilerplate", "weight": 4,
     "suggestion": "'önemlidir' ya da somut bir yüklem kullanın."},
    {"pattern": r"kritik bir rol oynamaktadır", "label": "kritik bir rol oynamaktadır",
     "category": "boilerplate", "weight": 5,
     "suggestion": "'belirleyicidir' veya 'kontrol eder' kullanın."},
    {"pattern": r"kapsamlı bir şekilde ele alınmıştır", "label": "kapsamlı bir şekilde ele alınmıştır",
     "category": "boilerplate", "weight": 4,
     "suggestion": "'incelenmiştir' gibi sade bir yüklem kullanın."},
    {"pattern": r"literatürde önemli bir yer tutmaktadır",
     "label": "literatürde önemli bir yer tutmaktadır",
     "category": "boilerplate", "weight": 4,
     "suggestion": "Somut bir literatür konumu tanımlayın."},
    {"pattern": r"bu bağlamda", "label": "bu bağlamda", "category": "connective", "weight": 2,
     "suggestion": "'bu bağlamda' tekrar ediyor; bir kısmını silin."},
    {"pattern": r"günümüzde", "label": "günümüzde", "category": "boilerplate", "weight": 2,
     "suggestion": "Zaman girişini somutlaştırın ya da silin."},
    {"pattern": r"modern dünyada", "label": "modern dünyada", "category": "boilerplate",
     "weight": 5, "suggestion": "Klişe girişi silin."},
    {"pattern": r"ayrıca,", "label": "ayrıca", "category": "connective", "weight": 1,
     "suggestion": "'ayrıca' yoğunluğunu azaltın (bağlaç enflasyonu)."},
]

# ─── Deterministik Düzeltme Tablosu ───────────────────────────────────
# strength: light < balanced < strong
HUMANIZE_REPLACEMENTS: List[Dict] = [
    {"pattern": r"\bIt is (?:important|worth|crucial|notable) to note that\s*", "replace": "",
     "strength": "light"},
    {"pattern": r"\bIn conclusion,\s*", "replace": "", "strength": "light"},
    {"pattern": r"\bIn summary,\s*", "replace": "", "strength": "light"},
    {"pattern": r"\bFurthermore,\s*", "replace": "", "strength": "light"},
    {"pattern": r"\bMoreover,\s*", "replace": "", "strength": "light"},
    {"pattern": r"\b(?:delve into|delves into|delving into)\b", "replace": "examine",
     "strength": "light"},
    {"pattern": r"\bshed(?:s|ding)? light on\b", "replace": "clarify", "strength": "light"},
    {"pattern": r"\bplays? an? (?:crucial|vital|significant|key|pivotal) role\b",
     "replace": "is central", "strength": "light"},
    {"pattern": r"\bIn today'?s (?:world|rapidly evolving landscape),?\s*", "replace": "",
     "strength": "light"},
    {"pattern": r"önemle belirtmek gerekir ki\s*", "replace": "", "strength": "light"},
    {"pattern": r"dikkat çekicidir ki\s*", "replace": "", "strength": "light"},
    {"pattern": r"genel olarak değerlendirildiğinde,?\s*", "replace": "", "strength": "light"},
    {"pattern": r"modern dünyada,?\s*", "replace": "", "strength": "light"},
    {"pattern": r"kritik bir rol oynamaktadır", "replace": "belirleyicidir", "strength": "light"},
    {"pattern": r"kapsamlı bir şekilde ele alınmıştır", "replace": "incelenmiştir",
     "strength": "light"},
    {"pattern": r"(?:büyük|hayati|kritik) önem taşımaktadır", "replace": "önemlidir",
     "strength": "light"},
    {"pattern": r"literatürde önemli bir yer tutmaktadır", "replace": "literatürde sık ele alınmıştır",
     "strength": "balanced"},
    {"pattern": r"\ba (?:comprehensive|holistic) understanding\b", "replace": "a detailed understanding",
     "strength": "balanced"},
    {"pattern": r"\btestament to\b", "replace": "an indication of", "strength": "balanced"},
    {"pattern": r"\brapidly evolving\b", "replace": "recently advancing", "strength": "balanced"},
    {"pattern": r"\bunlock(?:ing)? the potential\b", "replace": "enable", "strength": "balanced"},
    {"pattern": r"\bgroundbreaking\b", "replace": "notable", "strength": "balanced"},
    {"pattern": r"\b(?:tapestry|realm|landscape) of\b", "replace": "field of", "strength": "balanced"},
    {"pattern": r"\bTo sum up,\s*", "replace": "", "strength": "balanced"},
    {"pattern": r"\bsonuç olarak,\s*", "replace": "", "strength": "balanced"},
    {"pattern": r"\bözetle,\s*", "replace": "", "strength": "balanced"},
]

# Fazla bağlaçları seyreltmek için kullanılan eşanlamlı havuzu
CONNECTIVE_ALTERNATIVES = {
    "ayrıca": ["bunun yanında", "ek olarak"],
    "bu bağlamda": ["bu kapsamda", "bu çerçevede"],
    "günümüzde": ["son yıllarda", "yakın dönemde"],
}

STRENGTH_ORDER = {"light": 0, "balanced": 1, "strong": 2}


def max_strength(strength: str) -> int:
    """Güç seviyesini sayısal eşiğe çevirir."""
    return STRENGTH_ORDER.get((strength or "balanced").lower(), 1)


def get_profile(profile_key: str) -> Dict:
    """Stil profilini döndürür; bilinmeyense varsayılana düşer."""
    key = (profile_key or "").strip().lower()
    return STYLE_PROFILES.get(key) or STYLE_PROFILES[DEFAULT_STYLE_PROFILE]


def list_profiles() -> List[Dict]:
    """Arayüzde gösterilecek profil listesi."""
    return [
        {"key": key, "label": cfg["label"], "description": cfg["description"]}
        for key, cfg in STYLE_PROFILES.items()
    ]