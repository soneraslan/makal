"""Hakem paneli ve revizyon motoru testleri (model olmadan, çevrimdışı)."""
import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from backend.projects.project_store import ProjectStore
from backend.review.reviewer_panel import (
    DEFAULT_PERSONAS, bind_item_evidence, deterministic_items, list_personas, load_report,
    parse_review_json, run_panel, save_report,
)
from backend.review.revision_engine import (
    apply_items, find_quote_span, list_versions, read_draft, read_version,
    recheck, revision_round, save_draft, save_version, write_diff,
)
from backend.agents.contracts import reviewer_contract

REFS = [
    {
        "citekey": "Krizan2015", "type": "journal-article",
        "authors": ["Krizan, D.", "De Cooman, B. C."], "year": "2015",
        "title": "Quenching and partitioning steel", "journal": "MSEA",
        "volume": "638", "pages": "342-350",
    }
]

DRAFT = (
    "## 1. Giriş\n\n"
    "Kalıntı östenit sünekliği artırır [[@Krizan2015|345]]. It is important to note that "
    "the process plays a crucial role in the final properties. Moreover, the results are "
    "a testament to modern metallurgy.\n\n"
    "## 2. Yöntem\n\nNumuneler 900 C'de tavlanmıştır [[@Krizan2015]].\n"
)


async def _failing_chat(*args, **kwargs):
    raise RuntimeError("offline test")


class ReviewerPanelParsingTests(unittest.TestCase):
    def test_parse_fenced_json(self):
        raw = '```json\n{"summary": "iyi", "scores": {"novelty": 4}, ' \
              '"recommendation": "minor_revision", "major_issues": [], "minor_issues": []}\n```'
        parsed = parse_review_json(raw)
        self.assertEqual(parsed["summary"], "iyi")
        self.assertEqual(parsed["scores"]["novelty"], 4)
        self.assertEqual(parsed["recommendation"], "minor_revision")

    def test_parse_json_with_surrounding_text(self):
        raw = 'İşte rapor: {"summary": "x", "recommendation": "reject"} umarım yardımcı olur'
        parsed = parse_review_json(raw)
        self.assertEqual(parsed["recommendation"], "reject")

    def test_parse_invalid_json_returns_empty(self):
        self.assertEqual(parse_review_json("hiç json yok"), {})
        self.assertEqual(parse_review_json(""), {})

    def test_parse_normalizes_issues_and_scores(self):
        raw = ('{"scores": {"novelty": "5 üzerinden 5"}, "recommendation": "Major Revision",'
               ' "major_issues": ["düz metin madde"],'
               ' "minor_issues": [{"comment": "x", "suggestion": "y"}]}')
        parsed = parse_review_json(raw)
        self.assertEqual(parsed["scores"]["novelty"], 5)
        self.assertEqual(parsed["recommendation"], "major_revision")
        self.assertEqual(parsed["major_issues"][0]["comment"], "düz metin madde")
        self.assertEqual(parsed["minor_issues"][0]["suggestion"], "y")

    def test_persona_listing(self):
        personas = list_personas()
        self.assertEqual(len(personas), len(DEFAULT_PERSONAS))
        keys = {p["key"] for p in personas}
        self.assertIn("methodology", keys)
        self.assertIn("citation", keys)
        self.assertIn("language", keys)


class DeterministicItemTests(unittest.TestCase):
    def test_items_have_ids_status_and_severity(self):
        style = {
            "flagged_patterns": [{
                "pattern": "x", "label": "test kalibi", "category": "boilerplate",
                "count": 3, "weight": 5, "suggestion": "düzelt",
            }],
            "metrics": {"sentences": 10, "burstiness_cv": 0.1},
            "connective_overuse": [{
                "connective": "ayrıca", "count": 3, "alternatives": ["ek olarak"],
            }],
        }
        audit = {
            "findings": [{
                "severity": "major", "type": "unknown_citekey",
                "message": "Bilinmeyen atıf", "evidence": "Yok2020",
            }],
        }
        items = deterministic_items(style, audit, round_number=2)

        self.assertTrue(items)
        ids = [i["id"] for i in items]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i["status"] == "open" for i in items))
        self.assertTrue(all(i["source"] == "deterministic" for i in items))

        unknown = next(i for i in items if i["persona"] == "citation")
        self.assertEqual(unknown["severity"], "major")
        self.assertIn("citekey", unknown["suggestion"])

        burst = next(i for i in items if "ritmi" in i["quote"] or "CV" in i["quote"])
        self.assertEqual(burst["severity"], "major")

    def test_binds_only_verifiable_manuscript_quotes_to_known_references(self):
        items = [
            {"id": "m-1", "quote": "Kalıntı östenit sünekliği artırır"},
            {"id": "m-2", "quote": "Taslakta yer almayan uzun bir alıntı"},
        ]
        bind_item_evidence(items, DRAFT, REFS)

        matched = items[0]["evidence"]
        self.assertTrue(matched["matched"])
        self.assertGreaterEqual(matched["start"], 0)
        self.assertEqual(matched["references"], [{
            "citekey": "Krizan2015", "page": "345", "known": True,
            "title": "Quenching and partitioning steel",
        }])

        unmatched = items[1]["evidence"]
        self.assertFalse(unmatched["matched"])
        self.assertIn("doğrulanamadı", unmatched["warning"])

    def test_reviewer_contract_reports_verified_and_unverified_quote_counts(self):
        items = [{"evidence": {"matched": True}}, {"evidence": {"warning": "bulunamadı"}}]
        contract = reviewer_contract(DRAFT, items)
        self.assertEqual(contract["role"], "reviewer")
        self.assertEqual(contract["verified_quotes"], 1)
        self.assertEqual(contract["unverified_quotes"], 1)
        self.assertEqual(contract["status"], "partially_verified")


class PanelRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_panel_runs_offline_and_reports_deterministic_items(self):
        with patch("backend.models.model_manager.ModelManager.ollama_chat",
                   side_effect=RuntimeError("offline")):
            report = await run_panel(
                draft=DRAFT, refs=REFS, style_key="ieee",
                personas=["language", "citation"], round_number=1,
            )

        self.assertEqual(report["round"], 1)
        self.assertTrue(report["items"])
        self.assertIn("summary", report)
        self.assertIn("objective_checks", report)
        self.assertTrue(report["summary"]["persona_count"] >= 1)
        self.assertIn(report["summary"]["recommendation"],
                      ("accept", "minor_revision", "major_revision", "reject"))
        self.assertEqual(
            set(report["objective_checks"]["style"]) >= {"ai_trace_score", "risk_level"},
            True,
        )

    async def test_major_items_force_at_least_major_revision(self):
        with patch("backend.models.model_manager.ModelManager.ollama_chat",
                   side_effect=RuntimeError("offline")):
            report = await run_panel(
                draft="Metin [[@Yok2020]] uydurma atif ve (Sahte & Yazar, 1999) icerir.",
                refs=REFS, style_key="ieee", personas=["citation"], round_number=1,
            )

        if report["summary"]["major_count"] > 0:
            self.assertEqual(report["summary"]["recommendation"], "major_revision")

    async def test_save_and_load_report(self):
        tmp = tempfile.mkdtemp(prefix="makal_panel_")
        try:
            store = ProjectStore(root=tmp)
            store.create_project(title="Test", project_id="p")

            with patch("backend.projects.project_store.project_store", store):
                rel = save_report("p", {"round": 1, "items": []}, "round1")
                self.assertEqual(rel, "reviews/round1_report.json")
                loaded = load_report("p", "round1")
                self.assertEqual(loaded["round"], 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class RevisionEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="makal_rev_")
        self.store = ProjectStore(root=self.tmp)
        self.store.create_project(title="Revizyon", project_id="r")
        self._original_root = None

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_find_quote_span_exact_and_fuzzy(self):
        text = "Kalıntı östenit  sünekliği   artırır ve sonuçlar tutarlıdır."
        span = find_quote_span(text, "sünekliği artırır")
        self.assertIsNotNone(span)
        self.assertEqual(text[span[0]:span[1]], "sünekliği   artırır")

        self.assertIsNone(find_quote_span(text, "kısa"))
        self.assertIsNone(find_quote_span(text, "tamamen farklı bir cümle yapısı burada"))

    def test_version_and_diff_helpers(self):
        from backend.review import revision_engine as engine

        original_root = engine.project_store.root
        engine.project_store.root = self.tmp
        try:
            rel = save_draft("r", "ilk metin")
            self.assertEqual(rel, "drafts/draft.md")
            self.assertEqual(read_draft("r"), "ilk metin")

            version = save_version("r", "ikinci metin", "test")
            self.assertTrue(version.startswith("drafts/versions/"))
            self.assertEqual(read_version("r", os.path.basename(version)), "ikinci metin")

            versions = list_versions("r")
            self.assertEqual(len(versions), 1)

            diff_path = write_diff("r", "a\nb\n", "a\nc\n", "test")
            self.assertTrue(diff_path.endswith(".md"))
        finally:
            engine.project_store.root = original_root

    def test_recheck_reports_pass_fail(self):
        clean = recheck("Kalıntı östenit sünekliği artırır [[@Krizan2015|345]]. "
                        "Numuneler 900 C'de tavlanmıştır [[@Krizan2015]].", REFS, "ieee")
        dirty = recheck("It is important to note that this plays a crucial role. "
                        "Moreover, this is a testament. (Sahte, 1999)", REFS, "ieee")

        self.assertTrue(clean["style_ok"])
        self.assertTrue(clean["citations_ok"])
        self.assertTrue(clean["passed"])
        self.assertFalse(dirty["passed"])


class RevisionRoundAsyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="makal_round_")
        self.store = ProjectStore(root=self.tmp)
        self.store.create_project(title="Tur", project_id="t")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    async def test_apply_items_offline_applies_language_items_only(self):
        items = [
            {"id": "lang-1", "persona": "language", "severity": "minor",
             "comment": "İnsansı üslup", "suggestion": "Klişeleri temizle"},
            {"id": "cit-1", "persona": "citation", "severity": "major",
             "comment": "Atıf sorunu", "suggestion": "Düzelt", "quote": "[[@Yok2020]]"},
        ]
        result = await apply_items(
            text=DRAFT, items=items, use_model=False,
            style_profile="technical_engineering",
        )

        self.assertLess(
            result["text"].count("It is important to note"), 1
        )
        applied_ids = {a["id"] for a in result["applied"]}
        self.assertIn("language-pass", applied_ids)

        skipped_ids = {s["id"] for s in result["skipped"]}
        self.assertIn("cit-1", skipped_ids)

    async def test_revision_round_saves_versions_and_diff(self):
        from backend.review import revision_engine as engine

        original_root = engine.project_store.root
        engine.project_store.root = self.tmp
        try:
            items = [{
                "id": "lang-1", "persona": "language", "severity": "minor",
                "comment": "clişe temizliği", "suggestion": "Klişeleri kaldır",
            }]
            result = await revision_round(
                project_id="t", text=DRAFT, items=items, refs=REFS,
                style_key="ieee", style_profile="technical_engineering",
                round_number=1, use_model=False,
            )

            self.assertIn("text", result)
            self.assertIn("improvement", result)
            self.assertTrue(result["changed"])
            self.assertFalse(result["rolled_back"])
            self.assertGreaterEqual(result["improvement"]["ai_trace_score"], 0)
            self.assertIsNotNone(result["diff_path"])
            self.assertEqual(len(list_versions("t")), 2)
            self.assertNotEqual(read_draft("t"), "")
        finally:
            engine.project_store.root = original_root

    async def test_revision_round_rolls_back_when_text_gets_worse(self):
        from backend.review import revision_engine as engine

        original_root = engine.project_store.root
        engine.project_store.root = self.tmp
        worse_text = DRAFT + (
            " It is important to note that moreover furthermore in conclusion this plays a "
            "crucial role and is a testament to groundbreaking scope."
        )
        fake = {
            "text": worse_text, "applied": [], "skipped": [], "warnings": [],
            "instructions_used": [],
        }

        try:
            with patch.object(engine, "apply_items", new=AsyncMock(return_value=fake)):
                result = await revision_round(
                    project_id="t", text=DRAFT, items=[{"id": "x", "comment": "y"}],
                    refs=REFS, style_key="ieee", round_number=1, use_model=False,
                )

            self.assertTrue(result["rolled_back"])
            self.assertFalse(result["changed"])
            self.assertEqual(result["text"].strip(), DRAFT.strip())
        finally:
            engine.project_store.root = original_root


if __name__ == "__main__":
    unittest.main()
