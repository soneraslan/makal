"""Araştırma tasarımını eksik veri uydurmadan gözden geçiren yöntem ajanı."""
from typing import Dict, List


_CHECKS = [
    ("Araştırma deseni", ("kesitsel", "deneysel", "nitel", "nicel", "karma", "vaka", "kohort", "tarama", "retrospektif"),
     "Çalışma deseni (ör. kesitsel, deneysel, nitel) ve gerekçesi belirtilmeli."),
    ("Evren ve örneklem", ("örneklem", "katılımc", "numune", "hasta", "grup", "dahil", "hariç", "n="),
     "Evren, dahil/dışlama ölçütleri, örneklem büyüklüğü ve seçme yöntemi netleştirilmeli."),
    ("Ölçüm ve değişkenler", ("ölç", "ölçek", "değişken", "sonlanım", "outcome", "sensör", "test"),
     "Birincil/ikincil değişkenler ile ölçüm aracı, zaman noktası ve birim tanımlanmalı."),
    ("Uygulama akışı", ("prosedür", "uygulama", "işlem", "müdahale", "protokol", "aşama"),
     "Veri toplama veya müdahale adımları, karşılaştırma grubu ve sapma yönetimi açıklanmalı."),
    ("Analiz planı", ("analiz", "istatistik", "kodlama", "tematik", "regresyon", "test", "p değeri", "güç"),
     "Analiz yöntemi, varsayım kontrolleri, eksik veri ve çoklu karşılaştırma yaklaşımı belirtilmeli."),
    ("Etik ve tekrar üretilebilirlik", ("etik", "onam", "izin", "anonim", "gizlilik", "veri yönet", "depo", "ön kayıt"),
     "Etik/onam durumu, veri güvenliği ve mümkünse protokol-veri-kod paylaşım planı açıklanmalı."),
]


def _normalized(text: str) -> str:
    return (text or "").casefold()


class MethodDesignAgent:
    """Kullanıcının verdiği tasarımı denetlenebilir bir kontrol listesine çevirir.

    Model veya kaynak metninden olgu üretmez. "Belirtilmemiş" bir tasarım
    boşluğu demektir; araştırmanın geçersiz olduğu anlamına gelmez.
    """

    def review(
        self,
        research_topic: str = "",
        research_objective: str = "",
        design: str = "",
        language: str = "tr",
    ) -> Dict:
        haystack = _normalized(" ".join((research_topic, research_objective, design)))
        checklist: List[Dict] = []
        for label, keywords, prompt in _CHECKS:
            described = any(keyword in haystack for keyword in keywords)
            checklist.append({
                "area": label,
                "status": "described" if described else "needs_clarification",
                "prompt": prompt,
            })

        questions = [item["prompt"] for item in checklist if item["status"] == "needs_clarification"]
        if not (design or "").strip():
            questions.insert(0, "Önce önerilen yöntemi serbest metinle yazın; kontrol listesi yalnızca verilen tasarımı inceler.")
        markdown = self._as_markdown(research_topic, research_objective, checklist, questions, language)
        return {
            "method": "deterministic_design_coverage_check",
            "topic": research_topic,
            "objective": research_objective,
            "checklist": checklist,
            "questions": questions,
            "coverage": sum(1 for item in checklist if item["status"] == "described"),
            "total_checks": len(checklist),
            "markdown": markdown,
            "limitations": (
                "Bu denetim anahtar sözcüklerle tasarım kapsamını kontrol eder; etik kurul, "
                "istatistiksel güç veya bilimsel geçerlilik onayı vermez."
            ),
        }

    @staticmethod
    def _as_markdown(topic: str, objective: str, checklist: List[Dict], questions: List[str], language: str) -> str:
        title = "## Yöntem Tasarımı Kontrolü" if str(language).lower().startswith("tr") else "## Method Design Review"
        lines = [title, "", f"- Konu: {topic or '—'}", f"- Amaç: {objective or '—'}", "", "| Alan | Durum |", "|---|---|"]
        for item in checklist:
            status = "Belirtildi" if item["status"] == "described" else "Netleştirilmeli"
            lines.append(f"| {item['area']} | {status} |")
        lines.extend(["", "### Netleştirme soruları", ""])
        lines.extend(f"- {question}" for question in questions) if questions else lines.append("- Temel tasarım alanları açıklanmış görünüyor; ayrıntıları protokolde doğrulayın.")
        lines.extend(["", "> Bu çıktı veri veya bulgu üretmez; yalnızca verilen tasarımdaki açık alanları görünür kılar."])
        return "\n".join(lines)


method_design_agent = MethodDesignAgent()
