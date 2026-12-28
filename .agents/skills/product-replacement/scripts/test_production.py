import base64
import json
import tempfile
import unittest
from pathlib import Path

import production as p


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.project = self.root / "project"
        self.sources = self.root / "sources"
        self.sources.mkdir()
        self.info = p.create_project(self.project, "商品", "黑色")
        p.create_batch(self.project, "batch1", "first")

    def add(self, item, role, ad_id=None):
        path = self.sources / (item + ".jpg")
        path.write_bytes(item.encode())
        return p.import_file(self.project, "batch1", item, role, path, ad_id)

    def test_identity_resume_and_two_ads(self):
        self.assertEqual(p.create_project(self.project, "商品", "黑色"), self.info)
        other = p.create_project(self.root / "other", "商品", "黑色")
        self.assertNotEqual(other["project_id"], self.info["project_id"])
        self.add("page", "landing")
        self.add("product", "product")
        self.add("a", "ad", "A")
        self.add("b", "ad", "B")
        self.assertEqual(p.verify(self.project, "batch1")["missing_roles"], [])
        self.assertEqual(len(p.verify(self.project, "batch1")["inputs"]), 4)
        self.assertEqual(self.add("a", "ad", "A")["ad_id"], "A")
        (self.sources / "a.jpg").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            p.import_file(self.project, "batch1", "a", "ad", self.sources / "a.jpg", "A")

    def test_symlink_rejected_and_retest_roles(self):
        source = self.sources / "original.jpg"
        source.write_bytes(b"original")
        link = self.sources / "link.jpg"
        link.symlink_to(source)
        with self.assertRaises(ValueError):
            p.import_file(self.project, "batch1", "x", "ad", link, "A")
        p.create_batch(self.project, "test", "retest")
        with self.assertRaises(ValueError):
            p.import_file(self.project, "test", "x", "reference_image", source)
        output = self.project / "batches" / "test" / "outputs" / "generated.jpg"
        output.parent.mkdir(parents=True)
        output.write_bytes(b"generated-in-batch")
        p.import_file(self.project, "test", "view", "reference_image", output)
        self.assertEqual(p.verify(self.project, "test")["inputs"][0]["role"], "reference_image")
        self.assertEqual(p.verify(self.project, "test")["missing_roles"], ["ad", "landing", "product"])
        output.write_bytes(b"modified")
        with self.assertRaises(ValueError):
            p.verify(self.project, "test")

    def test_export_ad_scope_and_manifest(self):
        self.add("page", "landing")
        self.add("product", "product")
        self.add("a", "ad", "A")
        self.add("b", "ad", "B")
        batch = self.project / "batches" / "batch1"
        outputs = batch / "outputs"
        outputs.mkdir()
        p.define_task(self.project, "batch1", "view", "product_view", ["input:product"], "正面")
        p.define_task(self.project, "batch1", "shotA", "shot_list", ["input:a"], "广告A分镜", "A")
        image = outputs / "view.ppm"
        image.write_bytes(b"P6\n1 1\n255\n\xff\x00\x00")
        p.complete_task(self.project, "batch1", "view", image)
        p.import_file(self.project, "batch1", "view-image", "reference_image", image)
        spec = self.root / "spec.json"
        spec.write_text(json.dumps({"model": "model", "ratio": "9:16", "resolution": "480p",
                                    "seconds": 19, "prompt": "sample", "images": ["view-image"], "videos": ["a"],
                                    "rehearsal": True}))
        out = self.root / "out"
        with self.assertRaisesRegex(ValueError, "分镜"):
            p.export(self.project, "batch1", "A", "one", out, spec)
        shot = outputs / "shots.md"
        shot.write_text("00:00 广告A开头", encoding="utf-8")
        p.complete_task(self.project, "batch1", "shotA", shot)
        unrelated = self.sources / "other.jpg"
        unrelated.write_bytes(b"not registered output")
        p.import_file(self.project, "batch1", "unregistered", "reference_image", unrelated)
        bad_spec = self.root / "bad.json"
        bad_spec.write_text(json.dumps({"images": ["unregistered"], "videos": ["a"], "rehearsal": True}))
        with self.assertRaisesRegex(ValueError, "产物记录"):
            p.export(self.project, "batch1", "A", "bad", self.root / "bad", bad_spec)
        p.export(self.project, "batch1", "A", "one", out, spec)
        plan = json.loads((out / "request.json").read_text())
        manifest = base64.b64decode(plan["replacement"]["manifest"])
        self.assertEqual(p.digest(manifest), plan["replacement"]["manifest_sha256"])
        self.assertEqual(plan["project"], self.info["canvas_project"])
        self.assertEqual(p.export(self.project, "batch1", "A", "one", out, spec)["plan"], str(out / "request.json"))
        page = batch / "records" / "page.json"
        saved = page.read_bytes()
        page.unlink()
        with self.assertRaises(ValueError):
            p.export(self.project, "batch1", "A", "missing", self.root / "missing", spec)
        page.write_bytes(saved)
        with self.assertRaises(ValueError):
            p.export(self.project, "batch1", "B", "two", self.root / "other", spec)
        image.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            p.export(self.project, "batch1", "A", "two", self.root / "damaged", spec)

    def test_tasks_resume_and_depend_on_actual_outputs(self):
        self.add("page", "landing")
        self.add("product", "product")
        self.add("a", "ad", "A")
        batch = self.project / "batches" / "batch1"
        outputs = batch / "outputs"
        outputs.mkdir()
        p.define_task(self.project, "batch1", "view", "product_view", ["input:product"], "正面")
        p.define_task(self.project, "batch1", "page01", "page_image", ["input:page", "task:view"], "站图 01")
        p.define_task(self.project, "batch1", "shotA", "shot_list", ["input:a"], "逐镜", "A")
        self.assertEqual(p.task_status(self.project, "batch1", "view")["status"], "pending")
        self.assertEqual(p.task_status(self.project, "batch1", "page01")["status"], "blocked")
        with self.assertRaises(ValueError):
            p.define_task(self.project, "batch1", "wrong", "shot_list", ["input:a"], "错广告", "B")
        image = outputs / "view.ppm"
        image.write_bytes(b"P6\n1 1\n255\n\xff\x00\x00")
        self.assertEqual(p.complete_task(self.project, "batch1", "view", image)["status"], "completed")
        self.assertEqual(p.complete_task(self.project, "batch1", "view", image)["status"], "completed")
        self.assertEqual(p.task_status(self.project, "batch1", "page01")["status"], "pending")
        page = outputs / "page.ppm"
        page.write_bytes(b"P6\n1 1\n255\n\x00\xff\x00")
        p.complete_task(self.project, "batch1", "page01", page)
        shot = outputs / "shots.md"
        shot.write_text("00:00 原片画面", encoding="utf-8")
        p.complete_task(self.project, "batch1", "shotA", shot)
        image.write_bytes(b"broken")
        self.assertEqual(p.task_status(self.project, "batch1", "view")["status"], "stale")
        self.assertEqual(p.task_status(self.project, "batch1", "page01")["status"], "blocked")
        self.assertEqual(p.task_status(self.project, "batch1", "shotA")["status"], "completed")


if __name__ == "__main__":
    unittest.main()
