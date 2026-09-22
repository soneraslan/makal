"""API uçtan uca akış testi (Ollama olmadan, TestClient ile)."""
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import config
from backend.projects.project_store import project_store

SAMPLE_SOURCE = (
    "Carbon partitioning into austenite after martensite transformation\n"
    "J. G. Speer, D. K. Matlock, B. C. De Cooman\n"
    "Acta Materialia, 2003\n"
    "doi:10.1016/S1359-6454(02)00560-8\n\n"
    "Abstract\n"
    "A new quenching and partitioning process is proposed in which carbon partitions from "
    "supersaturated martensite into retained austenite. The retained austenite fraction "
    "reached 12 vol.% after partitioning at 400 C for 10 s. Silicon suppresses carbide "
    "precipitation and stabilizes austenite at room temperature.\n"
    "Keywords: quenching, partitioning, retained austenite\n\n"
    "1. Introduction\n Advanced high strength steels require a balance of properties.\n"
)

class ApiFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="makal_api_")
        cls.original_root = project_store.root
        project_store.root = cls.tmp

        from app import app

        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        project_store.root = cls.original_root
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self._patch = patch(
            "backend.models.model_manager.ModelManager.ollama_chat",
            side_effect=RuntimeError("offline api test"),
        )
        self._patch.start()

    def tearDown(self):
        self._patch.stop()

    def _create_project(self, project_id="api-test"):
        response = self.client.post("/api/projects", json={
            "title": "Q&P Çeliklerinde Kalıntı Östenit",
            "topic": "quenching and partitioning",
            "objective": "kalıntı östenit kararlılığı",
            "citation_style": "elsevier_num",
            "target_journal": "Materials Science and Engineering: A",
            "project_id": project_id,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return project_id

    def _upload_source(self, project_id, filename="Speer2003.txt"):
        response = self.client.post(
            f"/api/documents/upload?project_id={project_id}",
            files={"file": (filename, io.BytesIO(SAMPLE_SOURCE.encode("utf-8")),
                            "text/plain")},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_health_and_system_status(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)

        status = self.client.get("/api/system/status").json()
        self.assertIn("embedder", status)
        self.assertIn(
            status["embedder"]["backend"],
            ("ollama", "hashing", "sentence-transformers"),
        )
        self.assertIn("memory_policy", status)
        self.assertGreaterEqual(status["memory_policy"]["max_open_vector_dbs"], 1)
        self.assertIn("providers", status)

    def test_cors_allows_only_configured_local_origins(self):
        allowed = config.cors_origins()[0]
        preflight = self.client.options("/api/health", headers={
            "Origin": allowed,
            "Access-Control-Request-Method": "GET",
        })
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(preflight.headers.get("access-control-allow-origin"), allowed)

        blocked = self.client.options("/api/health", headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "GET",
        })
        self.assertNotEqual(
            blocked.headers.get("access-control-allow-origin"), "https://untrusted.example"
        )

    def test_paper_generation_survives_vector_search_failure(self):
        project_id = self._create_project("paper-generation")
        sections = [
            "title", "abstract", "introduction",
            "materials_methods", "results_discussion", "conclusion",
        ]

        with patch(
            "backend.rag.vector_store.vector_store._collection",
            side_effect=TypeError("object of type 'int' has no len()"),
        ):
            response = self.client.post("/api/paper/generate", json={
                "research_topic": "test topic",
                "research_objective": "test objective",
                "agent_configs": {
                    section: {"model": "test-model", "provider": "ollama"}
                    for section in sections
                },
                "project_id": project_id,
            })

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["sections"], {})
        self.assertEqual(payload["status"], "failed")
        self.assertTrue(all(s["status"] == "error" for s in payload["agent_status"]))

    def test_models_and_providers_endpoints(self):
        models = self.client.get("/api/models").json()
        self.assertIn("openrouter", models["models"])
        self.assertIn("openrouter", models["providers"])
        self.assertIn("openai", models["models"])

        providers = self.client.get("/api/providers").json()
        self.assertEqual(
            set(providers["providers"].keys()), {"ollama", "lmstudio", "openai", "openrouter"}
        )
        self.assertEqual(providers["providers"]["openrouter"]["env_key"], "OPENROUTER_API_KEY")
        self.assertFalse(providers["providers"]["lmstudio"]["requires_key"])

        styles = self.client.get("/api/citations/styles").json()
        self.assertGreaterEqual(len(styles["styles"]), 12)
        for style in styles["styles"]:
            self.assertTrue(style["key"] and style["label"] and style["field"], style)

    def test_project_lifecycle_and_isolation(self):
        project_id = self._create_project("lifecycle")

        listed = self.client.get("/api/projects").json()
        self.assertTrue(any(p["id"] == project_id for p in listed["projects"]))

        detail = self.client.get(f"/api/projects/{project_id}").json()
        self.assertEqual(detail["citation_style"], "elsevier_num")
        self.assertEqual(detail["stats"]["sources"], 0)

        updated = self.client.patch(f"/api/projects/{project_id}",
                                    json={"citation_style": "apa7"}).json()
        self.assertEqual(updated["project"]["citation_style"], "apa7")

        self.assertEqual(
            self.client.get("/api/projects/yok-boyle-kasa").status_code, 404
        )

    def test_upload_creates_note_reference_and_vectors(self):
        project_id = self._create_project("upload")
        upload = self._upload_source(project_id)

        self.assertEqual(upload["status"], "success")
        self.assertTrue(upload["citekey"])
        self.assertGreater(upload["chunks_added"], 0)
        self.assertTrue(upload["note_path"].startswith("sources/"))

        references = self.client.get(
            f"/api/projects/{project_id}/references?style=elsevier_num"
        ).json()
        self.assertEqual(references["count"], 1)
        self.assertIn("Speer", references["references"][0]["formatted"])

        tree = self.client.get(f"/api/projects/{project_id}/vault/tree").json()
        names = [n["name"] for n in tree["tree"]]
        self.assertIn("00 Index.md", names)
        self.assertIn("sources", names)

        stats = self.client.get(f"/api/projects/{project_id}").json()
        self.assertEqual(stats["vectors"]["total_chunks"], upload["chunks_added"])

    def test_literature_matrix_is_project_scoped_and_evidence_linked(self):
        project_id = self._create_project("literature-matrix")
        uploaded = self._upload_source(project_id)

        matrix = self.client.get(
            f"/api/projects/{project_id}/literature-matrix",
            params={"query": "carbon partitioning", "limit": 10},
        )
        self.assertEqual(matrix.status_code, 200, matrix.text)
        payload = matrix.json()
        self.assertEqual(payload["project_id"], project_id)
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["rows"][0]["citekey"], uploaded["citekey"])
        self.assertIn(f"[[@{uploaded['citekey']}]]", payload["markdown"])
        self.assertEqual(payload["method"], "vault_metadata_and_retrieved_evidence")

    def test_method_review_uses_project_context_and_does_not_generate_findings(self):
        project_id = self._create_project("method-review")
        response = self.client.post(f"/api/projects/{project_id}/method-review", json={
            "design": "Kesitsel tasarımda katılımcılardan anketle veri toplanacak; regresyon analizi yapılacak."
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["project_id"], project_id)
        self.assertEqual(payload["method"], "deterministic_design_coverage_check")
        self.assertGreater(payload["coverage"], 0)
        self.assertIn("Konu: quenching and partitioning", payload["markdown"])

    def test_draft_document_exposes_stable_blocks_and_updates_one_block(self):
        project_id = self._create_project("document-model")
        content = "# Başlık\n\nİlk paragraf.\n\n- İlk madde\n- İkinci madde"
        saved = self.client.post(
            f"/api/projects/{project_id}/draft", json={"content": content}
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        document = saved.json()["document"]
        heading = document["blocks"][0]
        paragraph = document["blocks"][1]
        self.assertEqual(paragraph["type"], "paragraph")

        updated = self.client.patch(
            f"/api/projects/{project_id}/draft/blocks/{paragraph['id']}",
            json={"content": "Güncellenen paragraf."},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["block"]["id"], paragraph["id"])
        self.assertIn("Güncellenen paragraf.", updated.json()["content"])

        fetched = self.client.get(f"/api/projects/{project_id}/draft/document")
        self.assertEqual(fetched.status_code, 200, fetched.text)
        self.assertEqual(fetched.json()["document"]["blocks"][1]["id"], paragraph["id"])

        moved = self.client.post(
            f"/api/projects/{project_id}/draft/blocks/{paragraph['id']}/move",
            json={"direction": "up"},
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(moved.json()["document"]["blocks"][0]["id"], paragraph["id"])

        deleted = self.client.delete(
            f"/api/projects/{project_id}/draft/blocks/{heading['id']}"
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(deleted.json()["removed"]["id"], heading["id"])
        self.assertNotIn("# Başlık", deleted.json()["content"])

    def test_quality_evidence_search_uses_the_cited_claim_and_returns_page_link(self):
        project_id = self._create_project("claim-evidence")
        created = self.client.post(f"/api/projects/{project_id}/references", json={
            "authors": ["Doe, Jane"], "year": "2024", "title": "Evidence study",
        }).json()
        citekey = created["reference"]["citekey"]
        claim = f"The treatment improves corrosion resistance [[@{citekey}]]."
        evidence = [{
            "text": "The treatment improves corrosion resistance in tests.",
            "distance": 0.1,
            "metadata": {"citekey": citekey, "page": 4, "source_file": "evidence.pdf"},
        }]
        with patch("backend.api.routes.quality_judge.evaluate", new=AsyncMock(return_value={"passed": True})), \
             patch("backend.api.routes.retriever.retrieve_index_first", return_value=[]), \
             patch("backend.api.routes.vector_store.search", return_value=evidence) as search:
            response = self.client.post("/api/quality/evaluate", json={
                "generated_text": claim, "project_id": project_id,
            })
        self.assertEqual(response.status_code, 200, response.text)
        search.assert_called_once()
        self.assertIn("improves corrosion resistance", search.call_args.args[0])
        link = response.json()["citations"]["claim_support"]["claims"][0]["evidence_links"][0]
        self.assertEqual(link["page"], "4")
        self.assertEqual(link["source_file"], "evidence.pdf")

    def test_citation_reformat_converts_only_known_keys(self):
        project_id = self._create_project("citations")
        citekey = self._upload_source(project_id)["citekey"]

        draft = f"İddia bir [[@{citekey}|345]]. Bilinmeyen [[@Yok2020]]."
        response = self.client.post("/api/citations/reformat", json={
            "text": draft, "target_format": "elsevier_num", "project_id": project_id,
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()

        self.assertIn("[1, p. 345]", payload["converted_text"])
        self.assertIn("[[@Yok2020]]", payload["converted_text"])
        self.assertEqual(payload["unknown_citekeys"], ["Yok2020"])
        self.assertEqual(len(payload["entries"]), 1)

        audit = self.client.post("/api/citations/audit", json={
            "text": draft, "project_id": project_id,
        }).json()
        self.assertIn("Yok2020", audit["unknown_citekeys"])

    def test_every_advertised_citation_style_can_be_selected_for_reformatting(self):
        project_id = self._create_project("all-citation-styles")
        citekey = self._upload_source(project_id)["citekey"]
        styles_response = self.client.get("/api/citations/styles")
        self.assertEqual(styles_response.status_code, 200, styles_response.text)
        styles = styles_response.json()["styles"]
        self.assertGreaterEqual(len(styles), 16)

        for style in styles:
            response = self.client.post("/api/citations/reformat", json={
                "text": f"Kaynaklı iddia [[@{citekey}]].",
                "target_format": style["key"],
                "project_id": project_id,
            })
            self.assertEqual(response.status_code, 200, style["key"])
            payload = response.json()
            self.assertEqual(payload["format"], style["key"])
            self.assertEqual(len(payload["entries"]), 1)

    def test_style_analyze_and_humanize_endpoints(self):
        text = ("It is important to note that the process plays a crucial role. "
                "Moreover, this is a testament to modern metallurgy.")

        analysis = self.client.post("/api/style/analyze", json={
            "text": text, "profile": "technical_engineering",
        }).json()
        self.assertGreater(analysis["ai_trace_score"], 0)

        humanized = self.client.post("/api/style/humanize", json={
            "text": text, "use_model": False,
        }).json()
        self.assertLess(humanized["after"]["ai_trace_score"],
                        humanized["before"]["ai_trace_score"])
        self.assertTrue(humanized["citations_preserved"])

        profiles = self.client.get("/api/style/profiles").json()
        self.assertGreaterEqual(len(profiles["profiles"]), 4)

    def test_review_panel_and_apply_round_trip(self):
        project_id = self._create_project("review")
        citekey = self._upload_source(project_id)["citekey"]

        draft = (
            "## 1. Giriş\n\n"
            f"Kalıntı östenit sünekliği artırır [[@{citekey}|345]]. It is important to note "
            "that the process plays a crucial role in the final properties.\n"
        )

        panel = self.client.post(f"/api/projects/{project_id}/review/panel", json={
            "draft": draft, "personas": ["language", "citation"],
            "round_number": 1, "save": True,
        }).json()
        report = panel["report"]

        self.assertTrue(report["items"])
        self.assertIsNotNone(panel["report_label"])

        applied = self.client.post(f"/api/projects/{project_id}/review/apply", json={
            "draft": draft, "items": report["items"], "auto": False,
            "use_model": False, "round_number": 1,
        }).json()

        self.assertEqual(applied["mode"], "manual")
        self.assertLess(applied["text"].count("It is important to note"), 1)
        self.assertLess(applied["after"]["ai_trace_score"],
                        report["objective_checks"]["style"]["ai_trace_score"])

        rechecked = self.client.post(f"/api/projects/{project_id}/review/recheck", json={
            "draft": applied["text"],
        }).json()
        self.assertIn("style_ok", rechecked)

        reports = self.client.get(f"/api/projects/{project_id}/review/reports").json()
        self.assertGreaterEqual(reports["count"], 1)

    def test_auto_revision_round_endpoint(self):
        project_id = self._create_project("auto-rev")
        citekey = self._upload_source(project_id)["citekey"]

        draft = (f"Kalıntı östenit sünekliği artırır [[@{citekey}]]. It is important to note "
                 "that the process plays a crucial role in the final properties.")

        panel = self.client.post(f"/api/projects/{project_id}/review/panel", json={
            "draft": draft, "personas": ["language"], "round_number": 1, "save": False,
        }).json()

        result = self.client.post(f"/api/projects/{project_id}/review/apply", json={
            "draft": draft, "items": panel["report"]["items"], "auto": True,
            "use_model": False, "round_number": 1,
        }).json()

        self.assertEqual(result["mode"], "auto")
        self.assertIn("improvement", result)
        self.assertIn("after", result)

    def test_draft_versions_and_exports(self):
        project_id = self._create_project("export")
        citekey = self._upload_source(project_id)["citekey"]

        draft = f"## 1. Giriş\n\nKalıntı östenit [[@{citekey}]].\n"
        saved = self.client.post(f"/api/projects/{project_id}/draft", json={
            "content": draft, "save_version_file": True, "label": "test",
        }).json()
        self.assertEqual(saved["status"], "saved")
        self.assertTrue(saved["version"])

        self.assertEqual(
            self.client.get(f"/api/projects/{project_id}/draft").json()["content"], draft
        )
        self.assertEqual(
            len(self.client.get(f"/api/projects/{project_id}/versions").json()["versions"]),
            1,
        )

        for fmt, suffix in (("md", ".md"), ("docx", ".docx"), ("tex", ".tex"),
                            ("bib", ".bib"), ("json", ".json")):
            exported = self.client.post(f"/api/projects/{project_id}/export",
                                        json={"format": fmt}).json()
            self.assertEqual(exported["status"], "exported", fmt)
            self.assertTrue(exported["filename"].endswith(suffix), fmt)
            self.assertGreater(exported["size"], 0, fmt)

        self.assertEqual(
            self.client.post(f"/api/projects/{project_id}/export",
                             json={"format": "xyz"}).status_code, 400
        )

    def test_provider_settings_can_be_saved_and_cleared(self):
        """
        Anahtar kaydetme uç noktası .env'e yazar; testte GERÇEK .env'e
        dokunmamak için ENV_PATH geçici dosyaya yönlendirilir.
        """
        from backend.api import routes as routes_mod
        from backend.models import model_manager as mm_mod

        tmp_env = os.path.join(self.tmp, "provider_test.env")
        with open(tmp_env, "w", encoding="utf-8") as f:
            f.write("OPENROUTER_BASE_URL=https://openrouter.ai/api/v1\n")
            f.write("# yorum satiri korunmali\n")

        original_key = config.settings.OPENROUTER_API_KEY
        original_manager_key = mm_mod.model_manager.openrouter_key

        try:
            with patch.object(routes_mod, "ENV_PATH", Path(tmp_env)):
                fetched = self.client.get("/api/settings/providers").json()
                self.assertIn("openai", fetched["providers"])
                self.assertIn("openrouter", fetched["providers"])
                self.assertIn("ollama", fetched["providers"])

                saved = self.client.post("/api/settings/providers", json={
                    "provider": "openrouter",
                    "api_key": "sk-or-v1-testkey123456",
                    "model": "openai/gpt-4o-mini",
                })
                self.assertEqual(saved.status_code, 200, saved.text)
                body = saved.json()
                self.assertEqual(body["status"], "saved")
                self.assertEqual(body["provider"], "openrouter")

                written = body["written"]["updated"] + body["written"]["appended"]
                self.assertIn("OPENROUTER_API_KEY", written)

                content = open(tmp_env, encoding="utf-8").read()
                self.assertIn("OPENROUTER_API_KEY=sk-or-v1-testkey123456", content)
                self.assertIn("OPENROUTER_MODEL=openai/gpt-4o-mini", content)
                self.assertIn("# yorum satiri korunmali", content)

                # Anahtar arayüze maskeli döner, açık hali sızmaz
                details = self.client.get("/api/settings/providers").json()["providers"]
                self.assertTrue(details["openrouter"]["configured"])
                self.assertNotIn("testkey123456", details["openrouter"]["api_key_masked"])

                cleared = self.client.delete("/api/settings/providers/openrouter")
                self.assertEqual(cleared.status_code, 200, cleared.text)
                self.assertFalse(cleared.json()["providers"]["openrouter"]["configured"])

            # Geçersiz sağlayıcı reddedilir
            self.assertEqual(
                self.client.post("/api/settings/providers",
                                 json={"provider": "yok", "api_key": "x"}).status_code,
                400,
            )
            # Boş gövde reddedilir
            self.assertEqual(
                self.client.post("/api/settings/providers",
                                 json={"provider": "openai"}).status_code,
                400,
            )
        finally:
            config.settings.OPENROUTER_API_KEY = original_key
            mm_mod.model_manager.openrouter_key = original_manager_key

    def test_reference_crud_and_import_endpoints(self):
        project_id = self._create_project("refs")

        created = self.client.post(f"/api/projects/{project_id}/references", json={
            "authors": ["Krizan, D.", "De Cooman, B. C."],
            "year": "2015",
            "title": "Analysis of the mechanical behavior of a Q&P steel",
            "journal": "Materials Science and Engineering: A",
            "volume": "638", "pages": "342-350",
        }).json()
        self.assertTrue(created["created"])
        citekey = created["reference"]["citekey"]

        duplicate = self.client.post(f"/api/projects/{project_id}/references", json={
            "authors": ["Krizan, D."], "year": "2015",
            "title": "Analysis of the mechanical behavior of a Q&P steel",
        }).json()
        self.assertFalse(duplicate["created"])

        imported = self.client.post(f"/api/projects/{project_id}/references/import", json={
            "format": "bibtex",
            "content": "@article{Speer2003, author = {Speer, J. G.}, title = {Carbon "
                       "partitioning}, journal = {Acta Materialia}, year = {2003}}",
        }).json()
        self.assertEqual(imported["created"], 1)

        bibliography = self.client.get(
            f"/api/projects/{project_id}/bibliography?style=ieee"
        ).json()
        self.assertEqual(bibliography["count"], 2)

        deleted = self.client.delete(
            f"/api/projects/{project_id}/references/{citekey}"
        ).json()
        self.assertEqual(deleted["status"], "deleted")

        bibtex = self.client.get(f"/api/projects/{project_id}/references/export").json()
        self.assertIn("@article", bibtex["content"])

    def test_reference_verification_returns_comparison_without_mutating_record(self):
        project_id = self._create_project("verify-reference")
        created = self.client.post(f"/api/projects/{project_id}/references", json={
            "authors": ["Doe, Jane"], "year": "2024", "title": "Local title",
            "doi": "10.1000/example.1", "pages": "1-10",
        }).json()
        citekey = created["reference"]["citekey"]
        verified = {
            "status": "mismatch",
            "method": "crossref_doi_lookup",
            "reference": {"title": "Crossref title", "doi": "10.1000/example.1"},
            "differences": [{"field": "title", "local": "Local title", "crossref": "Crossref title"}],
            "update_requires_confirmation": True,
        }
        with patch("backend.api.routes.crossref_client.verify", new=AsyncMock(return_value=verified)):
            response = self.client.post(
                f"/api/projects/{project_id}/references/{citekey}/verify"
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "mismatch")
        stored = self.client.get(f"/api/projects/{project_id}/references").json()
        self.assertEqual(stored["references"][0]["title"], "Local title")

    def test_bibliography_search_does_not_add_results_to_a_project(self):
        search_results = [{
            "title": "Found title", "authors": ["Doe, Jane"], "year": "2024",
            "doi": "10.1000/example.1", "source": "crossref",
        }]
        with patch("backend.api.routes.crossref_client.search", new=AsyncMock(return_value=search_results)):
            response = self.client.get("/api/bibliography/search?query=found+title")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["results"], search_results)

    def test_crossref_batch_requires_explicit_confirmation_before_writing(self):
        project_id = self._create_project("crossref-batch")
        created = self.client.post(f"/api/projects/{project_id}/references", json={
            "authors": ["Doe, Jane"], "year": "2024", "title": "Local title",
            "doi": "10.1000/example.1", "pages": "1-10",
        }).json()
        citekey = created["reference"]["citekey"]
        verification = {
            "status": "mismatch",
            "reference": {"title": "Crossref title", "pages": "1-9", "doi": "10.1000/example.1"},
            "differences": [
                {"field": "title", "local": "Local title", "crossref": "Crossref title"},
                {"field": "pages", "local": "1-10", "crossref": "1-9"},
            ],
        }
        with patch("backend.api.routes.crossref_client.verify", new=AsyncMock(return_value=verification)):
            batch = self.client.post(
                f"/api/projects/{project_id}/references/verify-batch",
                json={"citekeys": [citekey]},
            )
        self.assertEqual(batch.status_code, 200, batch.text)
        self.assertEqual(batch.json()["mismatches"], 1)
        stored = self.client.get(f"/api/projects/{project_id}/references").json()["references"][0]
        self.assertEqual(stored["title"], "Local title")

        update = {"citekey": citekey, "reference": verification["reference"], "fields": ["title", "pages"]}
        rejected = self.client.post(
            f"/api/projects/{project_id}/references/apply-crossref",
            json={"updates": [update], "confirm": False},
        )
        self.assertEqual(rejected.status_code, 400)
        applied = self.client.post(
            f"/api/projects/{project_id}/references/apply-crossref",
            json={"updates": [update], "confirm": True},
        )
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(applied.json()["updated"][0]["fields"], ["pages", "title"])
        stored = self.client.get(f"/api/projects/{project_id}/references").json()["references"][0]
        self.assertEqual(stored["title"], "Crossref title")
        self.assertEqual(stored["pages"], "1-9")

    def test_project_backup_can_be_downloaded_and_restored_to_a_new_id(self):
        project_id = self._create_project("backup-api")
        self.client.post(f"/api/projects/{project_id}/draft", json={"content": "Yedek taslağı."})
        backup = self.client.post(f"/api/projects/{project_id}/backup")
        self.assertEqual(backup.status_code, 200, backup.text)
        self.assertGreaterEqual(backup.json()["files"], 3)
        archive = self.client.get(backup.json()["download_url"])
        self.assertEqual(archive.status_code, 200)

        restored = self.client.post(
            "/api/projects/restore?project_id=backup-restored",
            files={"file": ("backup.zip", archive.content, "application/zip")},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["project"]["id"], "backup-restored")
        draft = self.client.get("/api/projects/backup-restored/draft").json()
        self.assertEqual(draft["content"], "Yedek taslağı.")

    def test_review_preview_requires_explicit_acceptance_before_saving(self):
        project_id = self._create_project("review-preview")
        original = "İlk taslak cümlesi."
        candidate = "Hakem önizlemesinden gelen düzeltilmiş cümle."
        saved = self.client.post(
            f"/api/projects/{project_id}/draft",
            json={"content": original},
        )
        self.assertEqual(saved.status_code, 200, saved.text)

        items = [{
            "id": "language-1", "status": "open", "persona": "language",
            "title": "Dili sadeleştir", "description": "Önerilen değişiklik.",
        }]
        generated = {
            "text": candidate,
            "applied": [{"id": "language-1"}],
            "skipped": [],
            "warnings": [],
        }
        with patch("backend.api.routes.apply_items", new=AsyncMock(return_value=generated)):
            preview = self.client.post(
                f"/api/projects/{project_id}/review/preview",
                json={"draft": original, "items": items, "use_model": False},
            )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertTrue(preview.json()["changed"])
        self.assertIn("önerilen revizyon", preview.json()["diff"])

        # Önizleme üretimi kanonik taslağa yazmaz.
        current = self.client.get(f"/api/projects/{project_id}/draft")
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json()["content"], original)

        accepted = self.client.post(
            f"/api/projects/{project_id}/review/apply",
            json={
                "draft": original, "items": items, "use_model": False,
                "preview_id": preview.json()["preview_id"],
            },
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["text"], candidate)
        current = self.client.get(f"/api/projects/{project_id}/draft")
        self.assertEqual(current.json()["content"], candidate)

        # Aynı onay belirteci tekrar kullanılamaz.
        replay = self.client.post(
            f"/api/projects/{project_id}/review/apply",
            json={
                "draft": original, "items": items, "use_model": False,
                "preview_id": preview.json()["preview_id"],
            },
        )
        self.assertEqual(replay.status_code, 409)

    def test_bulk_reference_delete_cleans_source_notes_and_vectors(self):
        project_id = self._create_project("bulk-delete")
        upload = self._upload_source(project_id)

        removed = self.client.post(
            f"/api/projects/{project_id}/references/delete-many",
            json={"citekeys": [upload["citekey"]]},
        )

        self.assertEqual(removed.status_code, 200, removed.text)
        payload = removed.json()
        self.assertEqual(payload["references_removed"], 1)
        self.assertEqual(payload["notes_removed"], 1)
        self.assertGreater(payload["chunks_removed"], 0)
        self.assertEqual(
            self.client.get(f"/api/projects/{project_id}/references").json()["count"], 0
        )

    def test_generation_preserves_unused_references_and_source_files(self):
        project_id = self._create_project("cleanup-generation")
        used = self._upload_source(project_id)["citekey"]
        unused = self.client.post(f"/api/projects/{project_id}/references", json={
            "authors": ["Unused, A."], "year": "2020", "title": "Unused source",
        }).json()["reference"]["citekey"]
        sections = [
            "title", "abstract", "introduction",
            "materials_methods", "results_discussion", "conclusion",
        ]

        with patch(
            "backend.models.model_manager.ModelManager.ollama_chat",
            return_value=f"Grounded section [[@{used}]]",
        ):
            response = self.client.post(f"/api/paper/generate", json={
                "research_topic": "test topic",
                "research_objective": "test objective",
                "agent_configs": {
                    section: {"model": "test-model", "provider": "ollama"}
                    for section in sections
                },
                "project_id": project_id,
            })

        self.assertEqual(response.status_code, 200, response.text)
        cleanup = response.json()["reference_cleanup"]
        self.assertEqual(cleanup["removed"], [])
        self.assertTrue(cleanup["skipped"])
        listed = self.client.get(f"/api/projects/{project_id}/references").json()
        self.assertEqual({ref["citekey"] for ref in listed["references"]}, {used, unused})

    def test_source_delete_cleans_note_and_vectors(self):
        project_id = self._create_project("cleanup")
        self._upload_source(project_id)

        removed = self.client.delete(
            f"/api/projects/{project_id}/sources/Speer2003.txt"
        ).json()

        self.assertTrue(removed["file_removed"])
        self.assertGreaterEqual(removed["chunks_removed"], 1)
        self.assertEqual(removed["references_removed"], 1)

        stats = self.client.get(f"/api/projects/{project_id}").json()
        self.assertEqual(stats["vectors"]["total_chunks"], 0)
        self.assertEqual(stats["stats"]["notes"], 0)

    def test_vault_note_edit_and_reindex(self):
        project_id = self._create_project("vault-edit")
        upload = self._upload_source(project_id)
        path = upload["note_path"]

        note = self.client.get(
            f"/api/projects/{project_id}/vault/note", params={"path": path}
        ).json()["content"]
        self.assertIn("## Kaynak Metni (otomatik)", note)

        edited = note + "\n## Benim Notlarım\n\n- Bu sonuç tez için kritik.\n"
        saved = self.client.put(f"/api/projects/{project_id}/vault/note",
                                json={"path": path, "content": edited}).json()
        self.assertEqual(saved["status"], "saved")

        reindexed = self.client.post(
            f"/api/projects/{project_id}/vault/reindex-vectors"
        ).json()
        self.assertEqual(reindexed["status"], "reindexed")
        self.assertEqual(reindexed["notes_indexed"], 1)
        self.assertGreater(reindexed["chunks"], 0)

        concept = self.client.post(f"/api/projects/{project_id}/vault/concept", json={
            "name": "Kalıntı Östenit", "summary": "Sentez notu",
            "points": ["Karbon zenginleşmesi"], "sources": [upload["citekey"]],
        }).json()
        self.assertEqual(concept["status"], "created")

    def test_text_tools_forward_model_provider_and_instructions(self):
        with patch("backend.api.routes.model_manager.generate", return_value="edited") as generate:
            response = self.client.post("/api/tools/rewrite", json={
                "text": "Kısa metin.",
                "model": "openrouter/test-model",
                "provider": "openrouter",
                "instructions": "İki cümleye genişlet ve teknik tonu koru.",
            })

        self.assertEqual(response.status_code, 200, response.text)
        call = generate.call_args.kwargs
        self.assertEqual(call["provider"], "openrouter")
        self.assertEqual(call["model"], "openrouter/test-model")
        self.assertIn("İki cümleye genişlet", call["messages"][1]["content"])

    def test_section_agent_revises_short_draft(self):
        import asyncio
        from backend.agents.section_agents import SectionAgent

        short = "Kısa bir taslak."
        long = " ".join(["Akademik olarak desteklenen ayrıntılı cümle."] * 220)
        agent = SectionAgent("introduction", "test-model")

        with patch(
            "backend.agents.base_agent.model_manager.generate",
            side_effect=[short, long],
        ) as generate:
            result = asyncio.run(agent.execute({
                "research_topic": "test",
                "research_objective": "test",
                "context_chunks": [],
                "language": "tr",
                "max_tokens": 8192,
            }))

        self.assertEqual(result, long)
        self.assertEqual(generate.call_count, 2)
        self.assertIn("MANDATORY REVISION", generate.call_args.kwargs["messages"][-1]["content"])


if __name__ == "__main__":
    unittest.main()
