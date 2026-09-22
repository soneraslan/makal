"""Atıf stilleri, referans deposu ve atıf denetimi testleri."""
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from backend.citations.audit import audit_citations, audit_claim_support, semantic_claim_review
from backend.citations.reference_store import (
    ReferenceStore, parse_bibtex, parse_ris, to_bibtex,
)
from backend.citations.styles import (
    CITATION_STYLES, bibliography_entries, get_style, is_numbered,
    list_styles, resolve_citations,
)
from backend.citations.verification import compare_reference, crossref_reference
from backend.projects.project_store import ProjectStore

SAMPLE_REFS = [
    {
        "citekey": "Krizan2015",
        "type": "journal-article",
        "authors": ["Krizan, D.", "De Cooman, B. C."],
        "year": "2015",
        "title": "Analysis of the mechanical behavior of a quenching and partitioning steel",
        "journal": "Materials Science and Engineering: A",
        "volume": "638", "issue": "3", "pages": "342-350",
        "doi": "10.1016/j.msea.2015.04.065",
    },
    {
        "citekey": "Speer2003",
        "type": "journal-article",
        "authors": ["Speer, J. G.", "Matlock, D. K.", "De Cooman, B. C."],
        "year": "2003",
        "title": "Carbon partitioning into austenite after martensite transformation",
        "journal": "Acta Materialia",
        "volume": "51", "issue": "9", "pages": "2611-2622",
    },
]

BIBTEX = """
@article{Krizan2015,
  author = {Krizan, D. and De Cooman, B. C.},
  title = {Analysis of the mechanical behavior of a quenching and partitioning steel},
  journal = {Materials Science and Engineering: A},
  year = {2015}, volume = {638}, pages = {342-350}
}
"""

RIS = """TY  - JOUR
AU  - Speer, J. G.
TI  - Carbon partitioning into austenite
JO  - Acta Materialia
PY  - 2003
VL  - 51
SP  - 2611
EP  - 2622
ER  - 
"""


class CitationStyleTests(unittest.TestCase):
    def test_all_styles_registered_and_numbered_flag_matches(self):
        styles = list_styles()
        self.assertGreaterEqual(len(styles), 12)
        self.assertEqual(len(styles), len(CITATION_STYLES))

        for key in CITATION_STYLES:
            _, cfg = get_style(key)
            self.assertEqual(
                is_numbered(key), cfg["mode"] in ("numeric", "note"), key
            )

    def test_every_style_produces_bibliography_entry(self):
        surnames = ("Krizan", "Speer")
        for key in CITATION_STYLES:
            entries = bibliography_entries(key, SAMPLE_REFS)
            self.assertEqual(len(entries), 2, key)
            for entry in entries:
                self.assertTrue(entry["text"].strip(), key)
                self.assertTrue(
                    any(name in entry["text"] for name in surnames), f"{key}: {entry['text']}"
                )
            self.assertEqual(
                {e["citekey"] for e in entries}, {"Krizan2015", "Speer2003"}, key
            )

    def test_numeric_styles_number_by_appearance(self):
        text = "Birinci iddia [[@Speer2003]]. Ikinci iddia [[@Krizan2015]]."
        resolved = resolve_citations(text, "ieee", SAMPLE_REFS)

        self.assertIn("[1]", resolved["body"])
        self.assertIn("[2]", resolved["body"])
        self.assertEqual(resolved["index_map"]["Speer2003"], 1)
        self.assertEqual(resolved["index_map"]["Krizan2015"], 2)
        self.assertTrue(resolved["numbered"])
        self.assertLess(resolved["bibliography"].find("Speer"),
                        resolved["bibliography"].find("Krizan"))

    def test_author_date_styles_sort_alphabetically(self):
        resolved = resolve_citations(
            "Ikinci [[@Speer2003]] ve birinci [[@Krizan2015]].", "apa7", SAMPLE_REFS
        )
        self.assertIn("(Speer et al., 2003)", resolved["body"])
        self.assertIn("(Krizan & De Cooman, 2015)", resolved["body"])
        self.assertFalse(resolved["numbered"])
        self.assertLess(resolved["bibliography"].find("Krizan"),
                        resolved["bibliography"].find("Speer"))

    def test_locator_and_turkish_style_locator(self):
        ieee = resolve_citations("X [[@Krizan2015|345]]", "ieee", SAMPLE_REFS)
        self.assertIn("[1, p. 345]", ieee["body"])

        tr = resolve_citations("X [[@Krizan2015|345]]", "tridizin", SAMPLE_REFS)
        self.assertIn("s. 345", tr["body"])
        self.assertIn("ve", tr["body"])

    def test_unknown_citekey_is_reported_not_silently_accepted(self):
        resolved = resolve_citations(
            "X [[@Yok2020]] ve [[@Krizan2015]]", "ieee", SAMPLE_REFS
        )
        self.assertIn("[[@Yok2020]]", resolved["body"])
        self.assertEqual(resolved["unknown_citekeys"], ["Yok2020"])
        self.assertEqual(resolved["used_citekeys"], ["Krizan2015"])
        self.assertEqual(resolved["unused_citekeys"], ["Speer2003"])

    def test_style_hints_reference_target_journals(self):
        labels = {s["key"]: s for s in list_styles()}
        self.assertIn("Materials Science", labels["elsevier_num"]["field"])
        self.assertIn("TR Dizin", labels["tridizin"]["label"])

    def test_nature_style_uses_superscript_numbers_and_nature_bibliography(self):
        resolved = resolve_citations(
            "İlk [[@Speer2003]]. Sonra [[@Krizan2015]].", "nature", SAMPLE_REFS,
        )
        self.assertIn("¹", resolved["body"])
        self.assertIn("²", resolved["body"])
        self.assertNotIn("[1]", resolved["body"])
        first = resolved["entries"][0]["text"]
        self.assertTrue(first.startswith("1. Speer, J. G., Matlock, D. K. & De Cooman, B. C."))
        self.assertIn("Acta Materialia **51**, 2611-2622 (2003).", first)

        many_authors = {**SAMPLE_REFS[0], "citekey": "Many2026", "authors": [
            "Bir, A.", "Iki, B.", "Uc, C.", "Dort, D.", "Bes, E.", "Alti, F.",
        ]}
        entry = bibliography_entries("nature", [many_authors])[0]["text"]
        self.assertIn("Bir, A. et al.", entry)
        self.assertNotIn("Iki, B.", entry)

    def test_science_partner_style_uses_square_numbers_and_ten_author_limit(self):
        resolved = resolve_citations(
            "İlk [[@Speer2003]]. Sonra [[@Krizan2015]].", "science_partner", SAMPLE_REFS,
        )
        self.assertIn("[1]", resolved["body"])
        self.assertIn("[2]", resolved["body"])
        self.assertTrue(resolved["numbered"])
        first = resolved["entries"][0]["text"]
        self.assertTrue(first.startswith("[1] Speer JG, Matlock DK, De Cooman BC."))
        self.assertIn("Acta Materialia. 2003;51(9):2611-2622.", first)

        many_authors = {**SAMPLE_REFS[0], "citekey": "Many2026", "authors": [
            "Bir, A.", "Iki, B.", "Uc, C.", "Dort, D.", "Bes, E.", "Alti, F.",
            "Yedi, G.", "Sekiz, H.", "Dokuz, I.", "On, J.", "Onbir, K.",
        ]}
        entry = bibliography_entries("science_partner", [many_authors])[0]["text"]
        self.assertIn("On J, et al.", entry)
        self.assertNotIn("Onbir K", entry)

    def test_plos_style_uses_square_numbers_six_authors_and_labeled_doi(self):
        resolved = resolve_citations(
            "İlk [[@Speer2003]]. Sonra [[@Krizan2015]].", "plos", SAMPLE_REFS,
        )
        self.assertIn("[1]", resolved["body"])
        self.assertIn("[2]", resolved["body"])
        first = resolved["entries"][0]["text"]
        self.assertTrue(first.startswith("1. Speer JG, Matlock DK, De Cooman BC."))
        self.assertIn("Acta Materialia. 2003;51(9): 2611-2622.", first)
        second = resolved["entries"][1]["text"]
        self.assertTrue(second.endswith("doi: 10.1016/j.msea.2015.04.065."))

        many_authors = {**SAMPLE_REFS[0], "citekey": "Many2026", "authors": [
            "Bir, A.", "Iki, B.", "Uc, C.", "Dort, D.", "Bes, E.", "Alti, F.",
            "Yedi, G.",
        ]}
        entry = bibliography_entries("plos", [many_authors])[0]["text"]
        self.assertIn("Alti F, et al.", entry)
        self.assertNotIn("Yedi G", entry)


class SemanticClaimReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_semantic_review_accepts_only_schema_valid_conservative_verdicts(self):
        lexical = audit_claim_support(
            "Karbon bölümlenmesi kalıntı östeniti kararlılaştırır [[@Krizan2015]].",
            {"Krizan2015": [{
                "text": "Karbonun kalıntı östenite bölünmesi kararlılığı artırır.",
                "metadata": {"page": "345", "source_file": "paper.pdf"},
            }]},
        )
        with patch(
            "backend.models.model_manager.model_manager.generate",
            new=AsyncMock(return_value='{"verdict":"supported","reason":"Alıntı iddianın mekanizmasını doğrudan ifade ediyor."}'),
        ):
            review = await semantic_claim_review(lexical, "test-model", "ollama")
        self.assertEqual(review["status"], "supported")
        self.assertEqual(review["claims"][0]["verdict"], "supported")
        self.assertFalse(review["claims"][0].get("unavailable", False))


class ReferenceStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="makal_refs_")
        self.store = ProjectStore(root=self.tmp)
        self.refs = ReferenceStore(store=self.store)
        self.store.create_project(title="Test Kasası", project_id="test")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_generates_unique_citekey_and_dedupes(self):
        first, created = self.refs.add("test", dict(SAMPLE_REFS[0]))
        self.assertTrue(created)
        self.assertEqual(first["citekey"], "Krizan2015")

        duplicate, created_again = self.refs.add("test", dict(SAMPLE_REFS[0]))
        self.assertFalse(created_again)
        self.assertEqual(duplicate["citekey"], "Krizan2015")
        self.assertEqual(len(self.refs.load("test")), 1)

        same_title_new_year = {
            **SAMPLE_REFS[0], "citekey": None, "doi": "", "year": "2016",
        }
        added, created_third = self.refs.add("test", same_title_new_year)
        self.assertTrue(created_third)
        self.assertNotEqual(added["citekey"], "Krizan2015")

    def test_dedupe_by_doi_ignores_url_prefix(self):
        self.refs.add("test", {
            **SAMPLE_REFS[0],
            "doi": "https://doi.org/10.1016/j.msea.2015.04.065",
        })
        _, created = self.refs.add("test", {
            **SAMPLE_REFS[0], "citekey": None, "title": "Farklı başlık",
        })
        self.assertFalse(created)

    def test_bibtex_and_ris_import(self):
        bib_result = self.refs.import_bibtex("test", BIBTEX)
        self.assertEqual(len(bib_result["created"]), 1)

        ris_result = self.refs.import_ris("test", RIS)
        self.assertEqual(len(ris_result["created"]), 1)

        refs = self.refs.load("test")
        self.assertEqual(len(refs), 2)
        speer = next(r for r in refs if "Speer" in r["authors"][0])
        self.assertEqual(speer["pages"], "2611-2622")
        self.assertEqual(speer["journal"], "Acta Materialia")

    def test_bibtex_export_roundtrip(self):
        self.refs.add("test", dict(SAMPLE_REFS[0]))
        exported = self.refs.export_bibtex("test")
        self.assertIn("@article{Krizan2015", exported)

        reparsed = parse_bibtex(exported)
        self.assertEqual(len(reparsed), 1)
        self.assertIn("Krizan", reparsed[0]["authors"][0])
        self.assertEqual(reparsed[0]["volume"], "638")

    def test_update_and_delete(self):
        self.refs.add("test", dict(SAMPLE_REFS[0]))
        updated = self.refs.update("test", "Krizan2015", {"pages": "342-351"})
        self.assertEqual(updated["pages"], "342-351")
        self.assertTrue(self.refs.delete("test", "Krizan2015"))
        self.assertEqual(self.refs.load("test"), [])

    def test_to_bibtex_handles_dict_authors(self):
        content = to_bibtex([{
            "citekey": "X1", "authors": [{"family": "Krizan", "given": "D."}],
            "title": "T", "year": "2015",
        }])
        self.assertIn("Krizan, D.", content)


class CitationAuditTests(unittest.TestCase):
    def test_claim_support_reports_heuristic_alignment(self):
        report = audit_claim_support(
            "The alloy improves corrosion resistance [[@Krizan2015]].",
            {"Krizan2015": [{
                "text": "The alloy improves corrosion resistance in tests.",
                "distance": 0.12,
                "metadata": {"page": 7, "section": "Results", "source_file": "source.pdf"},
            }]},
        )
        self.assertEqual(report["status"], "supported")
        self.assertEqual(report["method"], "lexical_overlap_and_explicit_conflict_cues")
        link = report["claims"][0]["evidence_links"][0]
        self.assertEqual(link["page"], "7")
        self.assertEqual(link["source_file"], "source.pdf")

    def test_claim_support_marks_missing_evidence_uncertain(self):
        report = audit_claim_support(
            "The alloy doubles strength [[@Krizan2015]].",
            {"Krizan2015": [{"text": "The study describes surface observations."}]},
        )
        self.assertEqual(report["status"], "uncertain")
        self.assertEqual(len(report["uncertain_claims"]), 1)

    def test_claim_support_detects_explicit_numeric_contradiction(self):
        report = audit_claim_support(
            "The retained austenite fraction reached 12 vol.% [[@Speer2003]].",
            {"Speer2003": [{"text": "The retained austenite fraction reached 8 vol.% after treatment."}]},
        )
        self.assertEqual(report["status"], "contradicted")
        conflict = report["contradicted_claims"][0]["conflicts"][0]
        self.assertEqual(conflict["kind"], "numeric_mismatch")

    def test_claim_support_detects_explicit_negation_contradiction(self):
        report = audit_claim_support(
            "The treatment does not improve corrosion resistance [[@Krizan2015]].",
            {"Krizan2015": [{"text": "The treatment improves corrosion resistance in tests."}]},
        )
        self.assertEqual(report["status"], "contradicted")
        self.assertEqual(
            report["contradicted_claims"][0]["conflicts"][0]["kind"],
            "explicit_negation_mismatch",
        )

    def test_detects_unknown_and_unsupported_citations(self):
        text = (
            "İddia bir [[@Krizan2015]]. Bilinmeyen [[@Yok2020]]. "
            "Ayrıca (Sahte & Yazar, 1999) diye bir kaynak var."
        )
        report = audit_citations(text, SAMPLE_REFS, "ieee")

        self.assertIn("Yok2020", report["unknown_citekeys"])
        self.assertTrue(report["unsupported_inline_citations"])
        self.assertFalse(report["ok"])
        types = {f["type"] for f in report["findings"]}
        self.assertIn("unknown_citekey", types)
        self.assertIn("unsupported_inline_citation", types)
        self.assertIn("unused_reference", types)
        self.assertLess(report["score"], 100)

    def test_clean_text_scores_full(self):
        text = "İddia bir [[@Krizan2015|345]] ve ikinci iddia [[@Speer2003]]."
        report = audit_citations(text, SAMPLE_REFS, "ieee")
        self.assertTrue(report["ok"])
        self.assertEqual(report["unknown_citekeys"], [])
        self.assertEqual(report["counts"]["cited"], 2)

    def test_out_of_range_number_detected(self):
        report = audit_citations("Metin [9] ile atıf yapar.", SAMPLE_REFS, "ieee")
        self.assertIn(9, report["out_of_range_numbers"])


class BibliographicVerificationTests(unittest.TestCase):
    def test_crossref_record_maps_and_reports_only_real_differences(self):
        remote = crossref_reference({
            "type": "journal-article",
            "DOI": "10.1000/Example.1",
            "title": ["A Title: with punctuation"],
            "container-title": ["Journal X"],
            "author": [{"family": "Doe", "given": "Jane"}],
            "published-print": {"date-parts": [[2024, 1, 1]]},
            "volume": "10", "issue": "2", "page": "1-9",
        })
        local = {
            "doi": "https://doi.org/10.1000/example.1",
            "title": "A title with punctuation",
            "year": "2024", "journal": "Journal X", "volume": "10",
            "issue": "2", "pages": "1-10",
        }
        self.assertEqual(remote["authors"], ["Doe, Jane"])
        differences = compare_reference(local, remote)
        self.assertEqual(differences, [{"field": "pages", "local": "1-10", "crossref": "1-9"}])


if __name__ == "__main__":
    unittest.main()
