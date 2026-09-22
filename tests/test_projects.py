"""Kasa (proje) ve vault testleri."""
import os
import shutil
import tempfile
import unittest

from backend.citations.reference_store import ReferenceStore
from backend.projects.project_store import ProjectStore, slugify
from backend.rag.vector_store import VectorStore
from backend.projects.vault import (
    VaultManager, build_frontmatter, parse_frontmatter, strip_frontmatter,
)

REF = {
    "citekey": "Krizan2015_QP",
    "type": "journal-article",
    "authors": ["Krizan, D.", "De Cooman, B. C."],
    "year": "2015",
    "title": "Analysis of the mechanical behavior of a quenching and partitioning steel",
    "journal": "Materials Science and Engineering: A",
    "volume": "638", "pages": "342-350",
    "doi": "10.1016/j.msea.2015.04.065",
}


class ProjectStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="makal_proj_")
        self.store = ProjectStore(root=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_slugify_handles_turkish_characters(self):
        self.assertEqual(slugify("Kalıntı Östenit Çalışması"), "kalinti-ostenit-calismasi")
        self.assertEqual(slugify("!!!"), "proje")

    def test_create_project_builds_isolated_skeleton(self):
        meta = self.store.create_project(
            title="Q&P Çelikleri", citation_style="elsevier_num", project_id="qp"
        )
        base = self.store.project_dir("qp")

        for sub in ("sources", "vault/sources", "vectordb", "drafts/versions",
                    "reviews", "exports"):
            self.assertTrue(os.path.isdir(os.path.join(base, sub)), sub)

        self.assertTrue(os.path.isfile(os.path.join(base, "project.json")))
        self.assertTrue(os.path.isfile(os.path.join(base, "references.json")))
        self.assertTrue(os.path.isfile(
            os.path.join(base, "vault", ".obsidian", "app.json")
        ))
        self.assertEqual(meta["citation_style"], "elsevier_num")
        self.assertEqual(meta["style_profile"], "technical_engineering")

    def test_duplicate_project_raises(self):
        self.store.create_project(title="Bir", project_id="ayni")
        with self.assertRaises(FileExistsError):
            self.store.create_project(title="İki", project_id="ayni")

    def test_ensure_project_is_idempotent(self):
        first = self.store.ensure_project("varsayilan")
        second = self.store.ensure_project("varsayilan")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.store.list_projects()), 1)

    def test_projects_are_isolated_from_each_other(self):
        self.store.create_project(title="Makale A", project_id="a")
        self.store.create_project(title="Makale B", project_id="b")

        refs = ReferenceStore(store=self.store)
        refs.add("a", dict(REF))

        self.assertEqual(len(refs.load("a")), 1)
        self.assertEqual(len(refs.load("b")), 0)
        self.assertNotEqual(
            self.store.sub_path("a", "vectordb"),
            self.store.sub_path("b", "vectordb"),
        )

    def test_vector_store_resolves_projects_without_global_active_state(self):
        self.store.create_project(title="Makale A", project_id="a")
        self.store.create_project(title="Makale B", project_id="b")
        vectors = VectorStore(store=self.store)

        self.assertEqual(vectors.resolve_project("a"), "a")
        self.assertEqual(vectors.resolve_project("b"), "b")
        self.assertEqual(vectors.collection_name("a"), "proj_a")
        self.assertEqual(vectors.collection_name("b"), "proj_b")
        # Önceki isteklerin seçimi süreç geneline taşınmaz.
        self.assertEqual(vectors.active_project(), "default")

    def test_update_and_stats(self):
        self.store.create_project(title="Makale", project_id="m")
        updated = self.store.update_project(
            "m", citation_style="apa7", target_journal="MSEA"
        )
        self.assertEqual(updated["citation_style"], "apa7")
        self.assertEqual(updated["target_journal"], "MSEA")

        stats = self.store.get_stats("m")
        self.assertEqual(stats["sources"], 0)
        self.assertEqual(stats["references"], 0)

    def test_default_project_cannot_be_deleted(self):
        self.store.create_project(title="Varsayılan", project_id="default")
        with self.assertRaises(ValueError):
            self.store.delete_project("default")

    def test_backup_and_restore_preserve_project_files_and_reject_implicit_overwrite(self):
        self.store.create_project(title="Yedek", project_id="backup")
        draft = self.store.sub_path("backup", "drafts", "draft.md")
        with open(draft, "w", encoding="utf-8") as file:
            file.write("Kayıtlı taslak [[@Kaynak2024]].")

        backup = self.store.create_backup("backup")
        self.assertTrue(os.path.isfile(backup["path"]))
        self.assertGreaterEqual(backup["files"], 3)

        with self.assertRaises(FileExistsError):
            self.store.restore_backup(backup["path"], "backup")
        restored = self.store.restore_backup(backup["path"], "restored")
        self.assertEqual(restored["id"], "restored")
        with open(self.store.sub_path("restored", "drafts", "draft.md"), encoding="utf-8") as file:
            self.assertIn("Kayıtlı taslak", file.read())

    def test_relative_path_traversal_is_blocked(self):
        self.store.create_project(title="Güvenlik", project_id="sec")
        vault = VaultManager(store=self.store)
        with self.assertRaises(ValueError):
            vault.note_path("sec", "../../../gizli.md")


class VaultManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="makal_vault_")
        self.store = ProjectStore(root=self.tmp)
        self.store.create_project(title="Kasa Testi", project_id="v")
        self.vault = VaultManager(store=self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_frontmatter_roundtrip(self):
        block = build_frontmatter({
            "citekey": "X1", "title": "Başlık: iki nokta",
            "authors": ["Krizan, D."], "year": "2015", "tags": ["a", "b"],
        })
        parsed = parse_frontmatter(block + "\n# Gövde\n")
        self.assertEqual(parsed["citekey"], "X1")
        self.assertEqual(parsed["title"], "Başlık: iki nokta")
        self.assertEqual(parsed["authors"], ["Krizan, D."])
        self.assertEqual(parsed["tags"], ["a", "b"])
        self.assertTrue(strip_frontmatter(block + "\n# Gövde").startswith("# Gövde"))

    def test_write_source_note_creates_obsidian_note(self):
        rel = self.vault.write_source_note(
            "v", REF, summary="Kalıntı östenit sünekliği artırır.",
            quotes=[{"text": "Reached 12 vol.% austenite", "page": "345"}],
            tags=["QP-steel"], related=["Speer2003"],
        )
        self.assertEqual(rel, "sources/Krizan2015_QP.md")

        content = self.vault.read_note("v", rel)
        self.assertIn('citekey: "Krizan2015_QP"', content)
        self.assertIn("[[Speer2003]]", content)
        self.assertIn("(p. 345)", content)

        fm = parse_frontmatter(content)
        self.assertEqual(fm["journal"], "Materials Science and Engineering: A")

    def test_note_chunks_carry_citation_metadata(self):
        self.vault.write_source_note(
            "v", REF, summary="Özet metni burada.", tags=["QP"],
            quotes=[{"text": "The austenite fraction reached 12 vol.%", "page": "345"}],
        )
        chunks = self.vault.note_chunks("v", REF)

        self.assertTrue(chunks)
        meta = chunks[0]["metadata"]
        self.assertEqual(meta["citekey"], "Krizan2015_QP")
        self.assertEqual(meta["year"], "2015")
        self.assertEqual(meta["doc_id"], "Krizan2015_QP")
        self.assertEqual(meta["source"], "vault")
        self.assertTrue(any(c["metadata"].get("page") == "345" for c in chunks))

    def test_context_index_is_lightweight(self):
        self.vault.write_source_note("v", REF, summary="Kalıntı östenit özeti.", tags=["QP"])
        index = self.vault.context_index("v")
        self.assertEqual(len(index), 1)
        self.assertEqual(index[0]["citekey"], "Krizan2015_QP")
        self.assertEqual(index[0]["tags"], ["QP"])
        self.assertIn("Kalıntı", index[0]["summary"])

    def test_rebuild_index_and_stats(self):
        self.vault.write_source_note("v", REF, summary="Özet", tags=["QP-steel"])
        rel = self.vault.rebuild_index("v")
        self.assertEqual(rel, "00 Index.md")

        index_content = self.vault.read_note("v", "00 Index.md")
        self.assertIn("[[Krizan2015_QP]]", index_content)
        self.assertIn("#QP-steel", index_content)
        self.assertEqual(self.vault.get_stats("v")["notes"], 1)

    def test_concept_note_links_sources(self):
        rel = self.vault.write_concept_note(
            "v", "Kalıntı Östenit Kararlılığı",
            summary="Sentez", points=["Karbon zenginleşmesi"],
            sources=["Krizan2015_QP"],
        )
        self.assertTrue(rel.endswith(".md"))
        self.assertIn("[[Krizan2015_QP]]", self.vault.read_note("v", rel))

    def test_note_from_document_extracts_abstract(self):
        doc = {
            "full_text": (
                "Some paper title\nSpeer, J. G.\nActa Materialia 2003\n\n"
                "Abstract\n"
                "Carbon partitions from martensite into austenite during the partitioning "
                "step and the retained austenite fraction reaches twelve percent.\n"
                "Keywords: partitioning, austenite\n\n1. Introduction\nBody text here.\n"
            )
        }
        info = self.vault.write_note_from_document("v", REF, doc)
        self.assertTrue(info["abstract"])
        self.assertIn("partitions", info["abstract"])
        content = self.vault.read_note("v", info["note_path"])
        self.assertIn("## Kaynak Metni (otomatik)", content)


if __name__ == "__main__":
    unittest.main()
