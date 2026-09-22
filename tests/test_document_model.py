"""Blok kimlikli Markdown belge modeli testleri."""
import unittest

from backend.projects.document_model import parse_markdown_blocks, reconcile_blocks


class DocumentModelTests(unittest.TestCase):
    def test_changed_block_preserves_its_id_and_new_block_gets_one(self):
        original = reconcile_blocks(
            "project", "# Başlık\n\nİlk paragraf.\n\n- Birinci madde\n- İkinci madde"
        )
        paragraph_id = original["blocks"][1]["id"]
        updated = reconcile_blocks(
            "project", "# Başlık\n\nGüncellenen paragraf.\n\n- Birinci madde\n- İkinci madde\n\nYeni paragraf.",
            original,
        )
        self.assertEqual(updated["blocks"][1]["id"], paragraph_id)
        self.assertEqual(updated["blocks"][-1]["type"], "paragraph")
        self.assertTrue(updated["blocks"][-1]["id"].startswith("blk_"))

    def test_duplicate_content_blocks_receive_distinct_ids(self):
        model = reconcile_blocks("project", "Aynı metin.\n\nAynı metin.")
        self.assertEqual(len(model["blocks"]), 2)
        self.assertNotEqual(model["blocks"][0]["id"], model["blocks"][1]["id"])

    def test_rich_markdown_blocks_remain_single_editable_blocks(self):
        content = (
            "# Başlık\n\n"
            "> Kaynaklı bir alıntı.\n> İkinci satır.\n\n"
            "```python\nprint('merhaba')\n```\n\n"
            "---\n\nSon paragraf."
        )
        parsed = parse_markdown_blocks(content)
        self.assertEqual([block["type"] for block in parsed], [
            "heading", "quote", "code", "rule", "paragraph",
        ])
        self.assertEqual(parsed[1]["content"], "> Kaynaklı bir alıntı.\n> İkinci satır.")
        self.assertEqual(parsed[2]["content"], "```python\nprint('merhaba')\n```")

        model = reconcile_blocks("project", content)
        changed = reconcile_blocks(
            "project", content.replace("Son paragraf.", "Güncellenen paragraf."), model,
        )
        self.assertEqual(changed["blocks"][1]["id"], model["blocks"][1]["id"])
        self.assertEqual(changed["blocks"][2]["id"], model["blocks"][2]["id"])


if __name__ == "__main__":
    unittest.main()
