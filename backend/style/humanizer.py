"""
İnsansılaştırıcı (Humanizer) - AI izlerini temizleyen yazım motoru.

İki katmanlı çalışır:
  1. Deterministik katman: klişe/şablon ifadeleri ve bağlaç enflasyonunu
     kural tabanlı olarak temizler; model erişilemese bile çalışır.
  2. Model katmanı: seçilen stil profilinde, cümle ritmi çeşitlendirilmiş
     bir yeniden yazım ister; atıf jetonları ve sayısal veriler korunur.

Üretim sonrası atıf jetonları `[[@CiteKey]]` yerinde bırakılır; kaynakça
dönüşümü her zaman `citations/styles.py` içinde deterministik yapılır.
"""
import re
from typing import Dict, List, Optional, Tuple

from backend.style.detector import analyze_style
from backend.style.profiles import HUMANIZE_REPLACEMENTS, get_profile, max_strength

CITEKEY_GUARD = re.compile(r"\[\[@[^\]]+\]\]")
_PLACEHOLDER = "\u0001CK{}\u0001"

AI_CLICHE_LIST = (
    "delve, moreover, furthermore, it is important to note, in conclusion, "
    "plays a crucial role, testament to, shed light on, groundbreaking, "
    "önemle belirtmek gerekir ki, dikkat çekicidir ki, sonuç olarak, "
    "kritik bir rol oynamaktadır, kapsamlı bir şekilde ele alınmıştır"
)


def protect_citations(text: str) -> Tuple[str, List[str]]:
    """Atıf jetonlarını geçici yer tutucularla korur."""
    tokens: List[str] = []

    def _sub(match: "re.Match") -> str:
        tokens.append(match.group(0))
        return _PLACEHOLDER.format(len(tokens) - 1)

    return CITEKEY_GUARD.sub(_sub, text or ""), tokens


def restore_citations(text: str, tokens: List[str]) -> str:
    """Yer tutucuları yeniden atıf jetonlarına çevirir."""
    for i, token in enumerate(tokens):
        text = text.replace(_PLACEHOLDER.format(i), token)
    return text


def _normalize_whitespace(text: str) -> str:
    """Boşluk ve noktalama kusurlarını düzeltir."""
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\.\s*\.", ".", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def apply_deterministic_fixes(text: str, strength: str = "balanced") -> Tuple[str, List[Dict]]:
    """
    Kural tabanlı AI izi temizliği. Seçilen güç seviyesinden ağır kurallar
    uygulanmaz (light < balanced < strong).
    """
    threshold = max_strength(strength)
    applied: List[Dict] = []
    result = text or ""

    for rule in HUMANIZE_REPLACEMENTS:
        if max_strength(rule.get("strength", "light")) > threshold:
            continue
        new_text, count = re.subn(rule["pattern"], rule["replace"], result, flags=re.I)
        if count:
            applied.append({
                "pattern": rule["pattern"],
                "replacement": rule["replace"],
                "count": count,
            })
            result = new_text

    result = _normalize_whitespace(result)
    return result, applied


def format_style_brief(analysis: Dict, limit: int = 6) -> str:
    """
    Stil analizini, modele ve hakem paneline verilecek kısa bir brifinge çevirir.
    """
    metrics = analysis.get("metrics", {})
    lines = [
        f"- AI izi skoru: {analysis.get('ai_trace_score')} / 100 (risk: {analysis.get('risk_level')})",
        f"- Cümle uzunluğu ortalaması: {metrics.get('mean_sentence_len')} kelime, "
        f"ritim çeşitliliği (CV): {metrics.get('burstiness_cv')}",
        f"- Bağlaç yoğunluğu: {metrics.get('connective_per_100w')} / 100 kelime",
    ]

    patterns = analysis.get("flagged_patterns", [])[:limit]
    if patterns:
        lines.append("- Tespit edilen kalıplar:")
        for item in patterns:
            lines.append(f"  * {item['label']} ({item['count']}x) -> {item['suggestion']}")

    if analysis.get("flagged_sentences"):
        lines.append("- İşaretli cümleler (yeniden yazılmalı):")
        for item in analysis["flagged_sentences"][:limit]:
            lines.append(f"  * \"{item['sentence'][:160]}\" ({', '.join(item['reasons'])})")

    if analysis.get("suggestions"):
        lines.append("- Ek öneriler:")
        for tip in analysis["suggestions"][:limit]:
            lines.append(f"  * {tip}")

    return "\n".join(lines)


def _looks_degraded(output: str, original: str) -> bool:
    """Model çıktısının işe yaramaz (yedek metin / yapılandırma uyarısı) olup olmadığını sınar."""
    if not output or len(output.strip()) < 60:
        return True
    low = output.lower()
    if "yerel akademik devam" in low or "yerel yedek" in low or "kısa bir yerel" in low:
        return True
    # API anahtarı tanımlı olmayan sağlayıcı için dönen yapılandırma mesajı
    # üretim sonucu sayılmamalıdır.
    if "yapılandırılmadı" in low or "api_key" in low or "api anahtarı" in low:
        return True
    if original and len(output) < 0.35 * len(original):
        return True
    return False


def build_humanize_messages(
    masked_text: str,
    profile_key: str,
    strength: str,
    voice_sample: str = "",
    style_brief: str = "",
    extra_instructions: str = "",
) -> List[Dict[str, str]]:
    """İnsansılaştırma için model mesajlarını kurar."""
    profile = get_profile(profile_key)
    voice_block = ""
    if voice_sample.strip():
        voice_block = (
            "\nAUTHOR'S OWN WRITING SAMPLE (mimic this voice, do NOT copy sentences):\n"
            f'"""\n{voice_sample[:1500]}\n"""\n'
        )

    system = (
        "You are a senior academic editor. You rewrite machine-drafted academic prose "
        "into authentic human scholarly writing in the author's voice.\n\n"
        "HARD RULES:\n"
        "1. Preserve EVERY fact, number, unit, variable name, chemical formula and heading. "
        "Never add or remove information, never add new citations.\n"
        "2. Keep every citation placeholder token (format: \\u0001CKn\\u0001) untouched and in place.\n"
        "3. Keep the original language (Turkish text must stay Turkish, English stays English).\n"
        "4. Vary sentence length deliberately: mix 8-12 word sentences with 25-35 word sentences. "
        "Do not make all sentences the same length.\n"
        "5. Remove all AI clichés and boilerplate transitions.\n"
        f"   Banned: {AI_CLICHE_LIST}.\n"
        "6. Do not start more than one sentence in a paragraph with the same connective.\n"
        "7. Output ONLY the rewritten text - no preambles, no explanations, no markdown fences.\n\n"
        f"STYLE PROFILE ({profile['label']}): {profile['prompt']}"
    )

    user = (
        f"EDITING STRENGTH: {strength}\n"
        f"{voice_block}"
        f"\nDETECTED STYLE PROBLEMS (fix these explicitly):\n{style_brief}\n"
        f"{f'EXTRA INSTRUCTIONS: {extra_instructions}' if extra_instructions else ''}\n"
        f"\nTEXT TO REWRITE:\n{masked_text}"
    )

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


async def humanize(
    text: str,
    profile_key: Optional[str] = None,
    strength: Optional[str] = None,
    voice_sample: str = "",
    model: Optional[str] = None,
    provider: str = "ollama",
    use_model: bool = True,
    extra_instructions: str = "",
    max_tokens: int = 4096,
) -> Dict:
    """
    Metni insansı hale getirir: önce deterministik temizlik, sonra model bazlı
    ritim/üslup yeniden yazımı. Atıf jetonları ve sayısal veriler korunur.
    """
    from config import settings
    from backend.models.model_manager import model_manager

    profile_key = profile_key or settings.DEFAULT_STYLE_PROFILE
    strength = (strength or settings.DEFAULT_HUMANIZE_STRENGTH).lower()
    model = model or settings.OLLAMA_RAG_MODEL

    original = text or ""
    warnings: List[str] = []

    before = analyze_style(original, profile_key)

    masked, tokens = protect_citations(original)
    working, fixes = apply_deterministic_fixes(masked, strength)

    final_text = working
    used_model = False
    degraded = not use_model

    if use_model and working.strip():
        messages = build_humanize_messages(
            masked_text=working,
            profile_key=profile_key,
            strength=strength,
            voice_sample=voice_sample,
            style_brief=format_style_brief(before),
            extra_instructions=extra_instructions,
        )
        try:
            raw = await model_manager.generate(
                provider=provider, model=model, messages=messages,
                temperature=0.65, max_tokens=max_tokens, stream=False,
            )
            candidate = restore_citations((raw or "").strip(), tokens)

            if _looks_degraded(candidate, working):
                warnings.append("Model çıktısı yetersiz bulundu; deterministik düzeltmeler kullanıldı.")
                degraded = True
            elif len(CITEKEY_GUARD.findall(candidate)) < len(tokens):
                warnings.append("Model bazı atıf jetonlarını düşürdü; güvenlik için metin geri alındı.")
                degraded = True
            else:
                final_text = candidate
                used_model = True
        except Exception as e:
            warnings.append(f"Model hatası: {e}")
            degraded = True

    if not used_model:
        final_text = restore_citations(working, tokens)

    final_text, post_fixes = apply_deterministic_fixes(final_text, strength)
    if post_fixes:
        fixes = fixes + post_fixes

    # Yer tutucu artığı kalmasın
    leftover = re.findall(r"\u0001CK\d+\u0001", final_text)
    if leftover:
        final_text = restore_citations(final_text, tokens)

    after = analyze_style(final_text, profile_key)

    return {
        "text": final_text,
        "changed": final_text.strip() != original.strip(),
        "profile": profile_key,
        "strength": strength,
        "used_model": used_model,
        "degraded": degraded,
        "before": before,
        "after": after,
        "score_gain": round(before["ai_trace_score"] - after["ai_trace_score"], 1),
        "deterministic_fixes": fixes,
        "citations_preserved": len(CITEKEY_GUARD.findall(final_text)) >= len(tokens),
        "warnings": warnings,
    }
