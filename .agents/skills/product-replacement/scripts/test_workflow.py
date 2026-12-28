import tempfile
import unittest
from pathlib import Path

import production as p
import workflow as w


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        self.root = folder / "project"
        self.args = (self.root, "one")
        p.create_project(self.root, "商品", "黑色")
        p.create_batch(*self.args, "first")
        self.image = folder / "asset.png"
        self.image.write_bytes(bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
            "0000000d49444154789c63606060f80f00010401005fe5c34b0000000049454e44ae426082"))
        for item, role in [("product", "product"), ("site", "landing")]:
            p.import_file(*self.args, item, role, self.image)
        self.config = {"evidence": [{"id": "product", "use": "structure", "note": "整机轮廓"}],
                       "views": [{"id": "hero", "product": "product", "description": "正面"},
                                 {"id": "side", "product": "product", "description": "侧面"}],
                       "pages": [{"id": "p2", "landing": "site", "views": ["side"]},
                                 {"id": "p1", "landing": "site", "views": ["hero"]}],
                       "copy": "<商品>"}

    def test_resume_and_preview(self):
        self.assertEqual(w.plan(*self.args, self.config)["task"], "hero")
        with self.assertRaises(ValueError):
            w.receive(*self.args, "p2", self.image)
        second = w.receive(*self.args, "hero", self.image)
        self.assertEqual(second["task"], "side")
        self.assertEqual(w.plan(*self.args, self.config), second)
        self.assertEqual(w.receive(*self.args, "hero", self.image), second)
        with self.assertRaisesRegex(ValueError, "多个视角"):
            w.receive(*self.args, "side", self.image)
        other = self.image.with_name("other.png")
        other.write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError, "解码"):
            w.receive(*self.args, "side", other)
        other.write_bytes(self.image.read_bytes() + b"fixture")
        page = w.receive(*self.args, "side", other)
        self.assertEqual(page["task"], "p2")
        self.assertTrue(page["referenced_image_paths"][1].endswith("side.png"))
        w.receive(*self.args, "p2", self.image)
        with self.assertRaises(ValueError):
            w.preview(*self.args)
        w.receive(*self.args, "p1", self.image)
        result = w.preview(*self.args)
        preview = Path(result["preview"]).read_text()
        self.assertLess(preview.index("p2.png"), preview.index("p1.png"))
        self.assertIn("&lt;商品&gt;", preview)
        log = Path(result["differences"])
        self.assertEqual(len(p.read_json(log)), 2)
        log.write_text("[]")
        w.preview(*self.args)
        self.assertEqual(log.read_text(), "[]")
        self.assertEqual(len(p.verify(*self.args)["inputs"]), 4)

    def test_multiple_supplier_images_require_structure(self):
        p.import_file(*self.args, "color", "product", self.image)
        with self.assertRaisesRegex(ValueError, "逐张"):
            w.plan(*self.args, self.config)
        self.config["evidence"] = [{"id": "product", "use": "structure", "note": "外轮廓"},
                                   {"id": "color", "use": "color", "note": "配色"}]
        self.config["views"][0]["product"] = "color"
        with self.assertRaisesRegex(ValueError, "结构图"):
            w.plan(*self.args, self.config)
        self.config["views"][0]["product"] = "product"
        task = w.plan(*self.args, self.config)
        self.assertEqual([Path(f).name for f in task["referenced_image_paths"]], ["product.png", "color.png"])
        self.assertIn("图2仅用于配色", task["prompt"])

    def test_only_supplier_photo_still_needs_structure_evidence(self):
        for use in (None, "color", "detail", "exclude"):
            config = dict(self.config)
            if use:
                config["evidence"] = [{"id": "product", "use": use, "note": "色卡或局部"}]
            else:
                del config["evidence"]
            with self.subTest(use=use), self.assertRaises(ValueError):
                w.plan(*self.args, config)
        self.assertEqual(w.plan(*self.args, self.config)["task"], "hero")

    def test_pages_only_use_their_own_views(self):
        w.plan(*self.args, self.config)
        w.receive(*self.args, "hero", self.image)
        self.assertEqual(p.task_status(*self.args, "p1")["status"], "pending")
        self.assertEqual(p.task_status(*self.args, "p2")["status"], "blocked")
        with self.assertRaises(ValueError):
            w.receive(*self.args, "p1", self.image)
        side = self.image.with_name("side.png")
        side.write_bytes(self.image.read_bytes() + b"second view")
        w.receive(*self.args, "side", side)
        w.receive(*self.args, "p2", self.image)
        w.receive(*self.args, "p1", self.image)
        (self.root / "batches/one/outputs/side.png").write_bytes(b"broken")
        self.assertEqual(p.task_status(*self.args, "p1")["status"], "completed")
        self.assertEqual(p.task_status(*self.args, "p2")["status"], "blocked")
        with self.assertRaises(ValueError):
            w.preview(*self.args)

    def test_next_resumes_after_planning_interruption(self):
        folder = self.root / "batches/one"
        p.write_once(folder / "workflow.json", self.config)
        self.assertEqual(w.next_task(*self.args)["task"], "hero")
        w.receive(*self.args, "hero", self.image)
        self.assertEqual(w.next_task(*self.args)["task"], "side")

    def test_missing_page(self):
        self.config["pages"] = []
        with self.assertRaises(ValueError):
            w.plan(*self.args, self.config)
