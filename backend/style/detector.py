"""
AI İzi Dedektörü - Deterministik metin analizi.

LLM kullanmaz; cümle uzunluğu dağılımı (burstiness), bağlaç yoğunluğu,
kalıp ifadeler, tire/noktalı virgül kullanımı ve paragraf tekdüzeliği
üzerinden 0-100 arası bir "AI izi skoru" üretir. Skor düşükse metin
insan yazımına daha yakın demektir.
"""
import re
import statistics
from typing import Dict, List

from backend.style.profiles import (
    AI_TELL_PATTERNS, CONNECTIVE_ALTERNATIVES, get_profile,
)

SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
WORD_RE = re.compile(r"[A-Za-zÇĞİÖŞÜçğıöşü0-9'\-]+")

# Sık kullanılan bağlaçlar (yoğunluk ölçümü için)
CONNECTIVES = [
    "however", "moreover", "furthermore", "therefore", "thus", "hence",
    "consequently", "additionally", "nevertheless", "in addition", "overall",
    "ayrıca", "ancak", "fakat", "bununla birlikte", "dolayısıyla", "bu nedenle",
    "bu bağlamda", "buna karşın", "öte yandan", "sonuç olarak",
]

# Pasif yapı yaklaşık göstergeleri
PASSIVE_EN = re.compile(r"\b(?:is|are|was|were|be|been|being)\s+\w+(?:ed|en)\b", re.I)
PASSIVE_TR = re.compile(r"\b\w{4,}(?:l|n)(?:dı|di|du|dü|mış|miş|muş|müş|maktadır|mektedir)\b")


def _words(text: str) -> List[str]:
    return WORD_RE.findall(text or "")


def _sentences(text: str) -> List[str]:
    """Metni cümlelere böler (çok kısa parçaları eler)."""
    parts = SENTENCE_SPLIT.split((text or "").replace("\n", " "))
    return [p.strip() for p in parts if len(_words(p)) >= 3]


def _paragraphs(text: str) -> List[str]:
    return [b.strip() for b in re.split(r"\n\s*\n", text or "") if len(_words(b)) >= 5]


def detect_patterns(text: str) -> List[Dict]:
    """AI izi kalıplarını sayar ve her biri için öneri döndürür."""
    found: List[Dict] = []
    for item in AI_TELL_PATTERNS:
        matches = re.findall(item["pattern"], text or "", flags=re.I)
        if matches:
            found.append({
                "pattern": item["pattern"],
                "label": item.get("label") or str(matches[0]),
                "category": item["category"],
                "count": len(matches),
                "weight": item["weight"],
                "suggestion": item["suggestion"],
            })
    return sorted(found, key=lambda f: (-f["count"] * f["weight"], f["category"]))


def detect_connective_overuse(text: str) -> List[Dict]:
    """Tekrar eden bağlaçları (özellikle Türkçe) raporlar."""
    out: List[Dict] = []
    for conn, alternatives in CONNECTIVE_ALTERNATIVES.items():
        count = len(re.findall(rf"\b{re.escape(conn)}\b", text or "", re.I))
        if count >= 2:
            out.append({"connective": conn, "count": count, "alternatives": alternatives})
    return out


def analyze_style(text: str, profile_key: str = "technical_engineering") -> Dict:
    """
    Metnin stil metriklerini ve AI izi skorunu hesaplar.

    Returns:
        ai_trace_score (0-100, düşük = insani), risk_level, metrics,
        flagged_patterns, flagged_sentences, suggestions
    """
    text = text or ""
    profile = get_profile(profile_key)
    words = _words(text)
    sentences = _sentences(text)
    paragraphs = _paragraphs(text)

    word_count = max(1, len(words))
    lengths = [len(_words(s)) for s in sentences] or [0]

    mean_len = round(statistics.mean(lengths), 1) if lengths else 0.0
    std_len = round(statistics.pstdev(lengths), 1) if len(lengths) > 1 else 0.0
    burstiness = round(std_len / mean_len, 3) if mean_len else 0.0

    para_lengths = [len(_words(p)) for p in paragraphs] or [0]
    para_mean = statistics.mean(para_lengths)
    para_cv = (
        round(statistics.pstdev(para_lengths) / para_mean, 3)
        if len(para_lengths) > 1 and para_mean else 0.0
    )

    connective_count = sum(
        1 for sentence in sentences
        if any(sentence.lower().startswith(c) for c in CONNECTIVES)
    ) + sum(len(re.findall(rf"\b{re.escape(c)}\b", text, re.I)) for c in CONNECTIVES)
    connective_density = round(connective_count / word_count * 100, 2)

    em_dash_per_1000 = round((text.count("—") + text.count("–")) / word_count * 1000, 2)
    semicolon_per_1000 = round(text.count(";") / word_count * 1000, 2)

    passive_hits = len(PASSIVE_EN.findall(text)) + len(PASSIVE_TR.findall(text))
    passive_ratio = round(passive_hits / max(1, len(sentences)), 2)

    triples = [" ".join(words[i:i + 3]).lower() for i in range(max(0, len(words) - 2))]
    repeated_ratio = round(1 - len(set(triples)) / len(triples), 3) if triples else 0.0

    flagged = detect_patterns(text)
    pattern_penalty = sum(min(f["count"], 3) * f["weight"] for f in flagged)
    connective_overuse = detect_connective_overuse(text)

    # ─── Skor bileşenleri ─────────────────────────────────────────────
    score = 0.0
    suggestions: List[str] = []

    if len(sentences) >= 5:
        if burstiness < 0.25:
            score += 22
            suggestions.append(
                "Cümle uzunlukları fazla tekdüze. Kısa (8-12 kelime) ve uzun (25-35 kelime) "
                "cümleleri bilinçli olarak karıştırın."
            )
        elif burstiness < profile.get("burstiness_target", 0.45):
            score += 10
            suggestions.append("Cümle ritmini biraz daha çeşitlendirin (kısa cümle serpiştirin).")

    if connective_density > profile.get("connective_max_per_100w", 3.0) * 2:
        score += 14
        suggestions.append(
            f"Bağlaç yoğunluğu yüksek ({connective_density}/100 kelime). "
            "Geçişleri bağlaç yerine içerik bağlantısıyla kurun."
        )
    elif connective_density > profile.get("connective_max_per_100w", 3.0):
        score += 6

    for item in connective_overuse:
        score += min(item["count"], 3) * 2
        suggestions.append(
            f"'{item['connective']}' {item['count']} kez geçiyor; "
            f"bir kısmını {', '.join(item['alternatives'])} ile değiştirin."
        )

    if em_dash_per_1000 > 6:
        score += 8
        suggestions.append("Uzun tire (—) kullanımı fazla; bir kısmını virgül veya noktaya çevirin.")
    if semicolon_per_1000 > 8:
        score += 4

    if repeated_ratio > 0.75:
        score += 6
        suggestions.append("Kelime öbekleri tekrar ediyor; farklı yapılarla çeşitlendirin.")

    if para_cv < 0.3 and len(paragraphs) >= 4:
        score += 6
        suggestions.append("Paragraf uzunlukları birbirine çok benziyor; ritmi bozun.")

    score += min(40.0, pattern_penalty * 1.5)

    # ─── İşaretli cümleler ────────────────────────────────────────────
    flagged_sentences: List[Dict] = []
    for idx, sentence in enumerate(sentences):
        reasons = [
            f["label"] for f in flagged
            if re.search(f["pattern"], sentence, flags=re.I)
        ]
        if reasons or len(_words(sentence)) > 40:
            flagged_sentences.append({
                "index": idx,
                "sentence": sentence[:240],
                "reasons": reasons or ["aşırı uzun cümle"],
            })

    ai_trace_score = round(min(100.0, score), 1)
    risk_level = "low" if ai_trace_score < 25 else ("medium" if ai_trace_score < 50 else "high")

    return {
        "ai_trace_score": ai_trace_score,
        "risk_level": risk_level,
        "human_likeness": round(100 - ai_trace_score, 1),
        "profile": profile_key,
        "metrics": {
            "words": len(words),
            "sentences": len(sentences),
            "paragraphs": len(paragraphs),
            "mean_sentence_len": mean_len,
            "sentence_len_std": std_len,
            "burstiness_cv": burstiness,
            "paragraph_len_cv": para_cv,
            "connective_per_100w": connective_density,
            "em_dash_per_1000w": em_dash_per_1000,
            "semicolon_per_1000w": semicolon_per_1000,
            "passive_per_sentence": passive_ratio,
            "repeated_ngram_ratio": repeated_ratio,
        },
        "flagged_patterns": flagged,
        "flagged_sentences": flagged_sentences[:25],
        "connective_overuse": connective_overuse,
        "suggestions": suggestions,
        "pattern_hits": sum(f["count"] for f in flagged),
    }