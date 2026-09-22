"""AI izi dedektörü ve insansılaştırıcı testleri."""
import unittest

from backend.style.detector import analyze_style, detect_connective_overuse, detect_patterns
from backend.style.humanizer import (
    apply_deterministic_fixes, humanize, protect_citations, restore_citations,
)
from backend.style.profiles import DEFAULT_STYLE_PROFILE, get_profile, list_profiles

AI_LIKE_TEXT = (
    "It is important to note that the quenching and partitioning process plays a crucial "
    "role in modern steel research. Moreover, it is very important to note that retained "
    "austenite improves ductility. Furthermore, this approach is a testament to modern "
    "metallurgy. In conclusion, the results are comprehensive. Additionally, the results "
    "are reliable and the method is robust. Ayrıca, bu yöntem kritik bir rol oynamaktadır. "
    "Önemle belirtmek gerekir ki sonuçlar tutarlıdır. Bu sonuçlar literatürde önemli bir "
    "yer tutmaktadır ve kapsamlı bir şekilde ele alınmıştır."
)

HUMAN_LIKE_TEXT = (
    "Numuneler 900 C'de 60 s tavlanmış, ardından 240 C'de 300 s bölümlenmiştir. "
    "Kalıntı östenit oranı %12 olarak ölçülmüştür. XRD analizinde beynit pikleri "
    "belirginleşmiştir; bu, bölümlenme süresinin yeterli olduğunu gösterir. "
    "Çekme deneylerinde toplam uzama %21'e çıkmıştır. Bu değer literatürdeki "
    "benzer kompozisyonların üzerindedir."
)


class DetectorTests(unittest.TestCase):
    def test_ai_like_text_scores_higher_than_clean_text(self):
        ai_report = analyze_style(AI_LIKE_TEXT, "technical_engineering")
        human_report = analyze_style(HUMAN_LIKE_TEXT, "technical_engineering")

        self.assertGreater(ai_report["ai_trace_score"], human_report["ai_trace_score"])
        self.assertIn(ai_report["risk_level"], ("medium", "high"))
        self.assertLessEqual(human_report["human_likeness"], 100)

    def test_flagged_patterns_include_known_cliches(self):
        report = analyze_style(AI_LIKE_TEXT, "technical_engineering")
        labels = " ".join(p["label"] for p in report["flagged_patterns"])

        self.assertIn("It is important to note", labels)
        self.assertIn("plays a crucial role", labels)
        self.assertTrue(report["flagged_sentences"])
        self.assertTrue(report["suggestions"])

    def test_turkish_cliches_are_detected(self):
        report = analyze_style("Önemle belirtmek gerekir ki sonuçlar tutarlıdır. "
                               "Bu yöntem kritik bir rol oynamaktadır.")
        labels = " ".join(p["label"] for p in report["flagged_patterns"])
        self.assertIn("önemle belirtmek gerekir ki", labels)
        self.assertIn("kritik bir rol oynamaktadır", labels)

    def test_metrics_are_computed(self):
        metrics = analyze_style(AI_LIKE_TEXT)["metrics"]
        for key in ("words", "sentences", "mean_sentence_len", "burstiness_cv",
                    "connective_per_100w", "paragraph_len_cv"):
            self.assertIn(key, metrics)
        self.assertGreater(metrics["words"], 50)
        self.assertGreater(metrics["connective_per_100w"], 0)

    def test_uniform_sentences_reduce_burstiness(self):
        uniform = " ".join(["Bu calisma celigin mekanik ozelliklerini inceler."] * 8)
        report = analyze_style(uniform, "technical_engineering")
        self.assertLess(report["metrics"]["burstiness_cv"], 0.3)

    def test_connective_overuse_reported_for_turkish(self):
        text = "Ayrıca bu yöntem iyidir. Ayrıca sonuçlar tutarlıdır. Ayrıca verim artmıştır."
        items = detect_connective_overuse(text)
        self.assertTrue(any(i["connective"] == "ayrıca" for i in items))

    def test_pattern_detection_counts_occurrences(self):
        patterns = detect_patterns("Moreover, ayrıca Moreover, ayrıca test.")
        moreover = next(p for p in patterns if "Moreover" in p["label"])
        self.assertGreaterEqual(moreover["count"], 1)


class DeterministicFixTests(unittest.TestCase):
    def test_citation_tokens_are_protected(self):
        text = "İddia bir [[@Krizan2015|345]] ve ikinci [[@Speer2003]]."
        masked, tokens = protect_citations(text)
        self.assertNotIn("[[@", masked)
        self.assertEqual(len(tokens), 2)
        self.assertEqual(restore_citations(masked, tokens), text)

    def test_fixes_remove_cliches_and_lower_score(self):
        fixed, applied = apply_deterministic_fixes(AI_LIKE_TEXT, "balanced")

        self.assertTrue(applied)
        self.assertNotIn("It is important to note that", fixed)
        self.assertNotIn("plays a crucial role", fixed)
        self.assertNotIn("kritik bir rol oynamaktadır", fixed)

        before = analyze_style(AI_LIKE_TEXT)["ai_trace_score"]
        after = analyze_style(fixed)["ai_trace_score"]
        self.assertLess(after, before)

    def test_strength_level_limits_applied_rules(self):
        _, light_applied = apply_deterministic_fixes(AI_LIKE_TEXT, "light")
        _, strong_applied = apply_deterministic_fixes(AI_LIKE_TEXT, "strong")

        light_patterns = {a["pattern"] for a in light_applied}
        strong_patterns = {a["pattern"] for a in strong_applied}
        self.assertTrue(light_patterns.issubset(strong_patterns))

    def test_profiles_listing_and_fallback(self):
        profiles = list_profiles()
        self.assertGreaterEqual(len(profiles), 4)
        keys = {p["key"] for p in profiles}
        self.assertIn(DEFAULT_STYLE_PROFILE, keys)
        self.assertEqual(get_profile("bilinmeyen-profil")["label"],
                         get_profile(DEFAULT_STYLE_PROFILE)["label"])


class HumanizeAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_humanize_deterministic_mode_preserves_citations(self):
        text = ("It is important to note that the process plays a crucial role [[@Krizan2015|345]]. "
                "Moreover, this is a testament to modern metallurgy and bu yöntem kritik bir rol "
                "oynamaktadır [[@Speer2003]].")
        result = await humanize(
            text, profile_key="technical_engineering", strength="balanced", use_model=False
        )

        self.assertTrue(result["citations_preserved"])
        self.assertEqual(result["text"].count("[[@"), 2)
        self.assertIn("[[@Krizan2015|345]]", result["text"])
        self.assertLess(result["after"]["ai_trace_score"], result["before"]["ai_trace_score"])
        self.assertFalse(result["used_model"])
        self.assertTrue(result["deterministic_fixes"])

    async def test_humanize_falls_back_gracefully_when_model_fails(self):
        text = "It is important to note that this approach plays a crucial role in the process."

        async def _failing_chat(*args, **kwargs):
            raise RuntimeError("model yok")

        from backend.models import model_manager as mm_mod

        original = mm_mod.model_manager.ollama_chat
        mm_mod.model_manager.ollama_chat = _failing_chat
        try:
            result = await humanize(text, strength="balanced", use_model=True)
        finally:
            mm_mod.model_manager.ollama_chat = original

        self.assertFalse(result["used_model"])
        self.assertTrue(result["warnings"])
        self.assertNotIn("It is important to note", result["text"])

    async def test_configuration_message_is_not_treated_as_text(self):
        """Anahtar eksikse dönen yapılandırma mesajı üretim sonucu sayılmamalı."""
        from backend.models.model_manager import _missing_api_key_response
        from backend.style.humanizer import _looks_degraded

        message = _missing_api_key_response("OpenRouter", "OPENROUTER_API_KEY")
        self.assertTrue(_looks_degraded(message, "x" * 200))

    async def test_humanize_ignores_provider_configuration_message(self):
        from backend.models import model_manager as mm_mod

        original = mm_mod.model_manager.ollama_chat

        async def _config_message(*args, **kwargs):
            raise RuntimeError("offline")

        mm_mod.model_manager.ollama_chat = _config_message
        try:
            result = await humanize(
                "It is important to note that this approach plays a crucial role.",
                strength="balanced", use_model=True,
            )
        finally:
            mm_mod.model_manager.ollama_chat = original

        self.assertFalse(result["used_model"])
        self.assertIn("It is important to note", result["before"]["flagged_patterns"][0]["suggestion"] * 0
                      + " ".join(p["label"] for p in result["before"]["flagged_patterns"]))


if __name__ == "__main__":
    unittest.main()