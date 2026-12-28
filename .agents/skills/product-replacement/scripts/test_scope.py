"""两条广告共用同一批图片。所有输入和导出仅在临时目录。"""
import base64
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import production as p
import timeline
import workflow as w


class ScopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.args = (self.root, "batch")
        self.folder = self.root / "batches/batch"
        p.create_project(self.root, "临时测试", "白色")
        p.create_batch(*self.args, "first")
        for ad, color in [("A", "white"), ("B", "black")]:
            video = self.root / (ad + ".mp4")
            image = self.root / (ad + ".png")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            f"color={color}:s=64x64:r=5", "-frames:v", "5", "-c:v", "libx264",
                            str(video), "-frames:v", "1", str(image)], check=True)
            p.import_file(*self.args, "src" + ad, "ad", video, ad)
        self.image = self.root / "A.png"
        p.import_file(*self.args, "product", "product", self.image)
        p.import_file(*self.args, "site", "landing", self.image)
        self.config = {"evidence": [{"id": "product", "use": "structure", "note": "整机轮廓"}],
                       "views": [{"id": "front", "description": "正面", "product": "product"},
                                 {"id": "side", "description": "侧面", "product": "product"}],
                       "pages": [{"id": "page", "landing": "site", "views": ["front"]}]}
        self.spec = self.root / "plan.json"
        self.plan = dict(model="test", ratio="9:16", resolution="480p", seconds=1,
                         images=["front"], videos=["srcA"], prompt="合成样本A", rehearsal=True)
        p.write_once(self.spec, self.plan)

    def images(self, complete=True):
        w.plan(*self.args, self.config)
        w.receive(*self.args, "front", self.image)
        w.receive(*self.args, "side", self.root / "B.png")
        if complete:
            w.receive(*self.args, "page", self.image)

    def shots(self, ad):
        shot = {k: "无" for k in ("画面", "运镜", "动作", "保留", "替换", "画面文字", "字幕", "口播", "中文", "环境音")}
        shot.update({"end_frame": 5, "逐镜提示词": "展示整机。", "素材": "front" if ad == "A" else "side"})
        notes = self.root / (ad + ".json")
        p.write_once(notes, [shot])
        timeline.run(*self.args, ad, "src" + ad, "shot" + ad, notes)

    def prepare(self, ad, attempt, route, view=None, run_id=None, collect=True):
        view = view or ("front" if ad == "A" else "side")
        task = "bound-" + ad + "-" + attempt
        spec = self.root / (task + "-selection.json")
        choice = self.choice(ad_id=ad, attempt_id=attempt, workflow=route)
        p.write_once(spec, dict(choice=choice, videos=["src"+ad]))
        selected = p.select_video(*self.args, ad, attempt, spec)
        shot = {k: "无" for k in ("画面", "运镜", "动作", "保留", "替换", "画面文字", "字幕", "口播", "中文", "环境音")}
        shot.update({"end_frame": 5, "逐镜提示词": "展示整机。", "素材": view})
        raw = self.root / (task + ".txt")
        raw.write_bytes(("模拟工具原稿 " + ad + "，展示整机。\r\n").encode())
        draft = raw.with_suffix(".json")
        draft.write_text(json.dumps(dict(selected, prompt="合成样本"+ad, shots=[shot], images=[view],
                                         videos=["src"+ad], audios=[], original_sha256=p.digest(raw.read_bytes()), run_id=run_id or task)))
        if collect:
            timeline.run(*self.args, ad, "src"+ad, task, draft=draft, original=raw)
        return draft

    def export(self, attempt="one"):
        out = self.root / attempt
        p.export(*self.args, "A", attempt, out, self.spec)
        return p.read_json(out / "request.json")

    def choice(self, **changes):
        project = p.read_json(self.root / "project.json")["project_id"]
        choice = dict(project_id=project, batch_id="batch", ad_id="A", attempt_id="one",
                      workflow="chatcut-ugc", confirmed=True)
        return dict(choice, **changes)

    def test_invalid_export_does_not_reserve_choice(self):
        self.images()
        plan = dict(self.plan)
        del plan["rehearsal"]
        self.spec.write_text(json.dumps(plan))
        with self.assertRaisesRegex(ValueError, "视频分析技能"):
            self.export()
        self.spec.write_text(json.dumps(dict(plan, choice=self.choice())))
        with self.assertRaisesRegex(ValueError, "分镜"):
            self.export()
        self.assertFalse((self.folder / "choices").exists())
        self.shots("A")
        self.prepare("A","one","chatcut-ugc")
        self.export()
        self.spec.write_text(json.dumps(dict(plan, choice=self.choice(attempt_id="two"))))
        with self.assertRaises(ValueError):
            p.export(*self.args, "A", "two", self.root / "one", self.spec)
        self.spec.write_text(json.dumps(dict(plan, choice=self.choice(attempt_id="two", workflow="workbench"))))
        self.prepare("A","two","workbench")
        self.assertIn("爆款复刻工作台", self.export("two")["notes"])

    def test_choice_belongs_to_one_ad_attempt_and_stays_out_of_model_input(self):
        self.images()
        self.shots("A")
        baseline = self.export("preview")
        choice = self.choice()
        plan = dict(self.plan, rehearsal=False)
        self.spec.write_text(json.dumps(plan))
        with self.assertRaises(ValueError):
            self.export()
        for change in ({"confirmed": False}, {"confirmed": 1}, {"workflow": "local-ugc-ad"},
                       {"workflow": ["chatcut-ugc", "workbench"]}, {"workflow": "viral-video-cloner"},
                       {"workflows": ["workbench"]}, {"workflow": None}, {"attempt_id": "two"},
                       {"project_id": "other"}, {"batch_id": "other"}, {"ad_id": "B"}):
            self.spec.write_text(json.dumps(dict(plan, choice=dict(choice, **change))))
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.export()
        for bad in (None, [], [choice], {}, "chatcut-ugc"):
            self.spec.write_text(json.dumps(dict(plan, choice=bad)))
            with self.subTest(choice=bad), self.assertRaises(ValueError):
                self.export()
        raw = json.dumps(dict(plan, choice=choice))
        for field in ('"choice":', '"workflow":'):
            self.spec.write_text(raw.replace(field, field + ' "workbench", ' + field))
            with self.subTest(duplicate=field), self.assertRaises(ValueError):
                self.export()
        self.assertFalse((self.root / "one").exists())
        self.assertFalse((self.folder / "choices").exists())
        self.spec.write_text(json.dumps(dict(plan, choice=choice)))
        self.prepare("A","one","chatcut-ugc")
        first = self.export()
        self.assertEqual(first, self.export())
        with self.assertRaises(ValueError):
            self.export("two")
        choice.update(workflow="workbench", attempt_id="two")
        self.spec.write_text(json.dumps(dict(plan, choice=choice)))
        self.prepare("A","two","workbench")
        second = self.export("two")
        for request, label, origin, version in [
                (first, "UGC 广告复刻（ChatCut）", "UGC Product Ad Recreation", "ae9a1889-b53c-4a83-98de-408554348a47"),
                (second, "爆款复刻工作台（GitHub · alyunzhangu）", "https://github.com/alyunzhangu/viral-replica-workbench",
                 "a4e6a37a5d0d5f9c1ee4263a0a79f812c29c501b")]:
            manifest = json.loads(base64.b64decode(request["replacement"]["manifest"]))
            self.assertEqual(manifest["video_skill"]["label"], label)
            self.assertIn(origin, manifest["video_skill"]["source"])
            self.assertIn(version, manifest["video_skill"]["version"])
            self.assertIn(label, request["notes"])
            self.assertIn("视频分析技能", request["notes"])
            self.assertNotIn("choice", request)
            self.assertNotIn("video_skill", request)
            for field in ("prompt", "storyboard", "images", "videos", "audios"):
                self.assertEqual(request[field], baseline[field])

    def test_recorded_choice_survives_interruption_and_different_output_directory(self):
        self.images()
        self.shots("A")
        self.shots("B")
        dry = dict(self.plan, choice=self.choice(workflow="workbench"))
        self.spec.write_text(json.dumps(dry))
        p.export(*self.args, "A", "one", self.root / "offline", self.spec)
        self.assertFalse((self.folder / "choices").exists())
        plan = dict(self.plan, rehearsal=False, choice=self.choice())
        self.spec.write_text(json.dumps(plan))
        self.prepare("A","one","chatcut-ugc")
        first = self.export()
        original = self.root / "one"
        manifest = p.read_json(original / "manifest.json")
        self.assertEqual(p.read_json(self.folder / "choices/A/one.json"),
                         {"choice": plan["choice"], "video_skill": manifest["video_skill"],
                          "source_sha256": manifest["draft"]["source_sha256"]})
        (original / "request.json").unlink()
        (original / "asset-front.png").unlink()
        alternate = self.root / "alternate"
        self.spec.write_text(json.dumps(dict(plan, choice=self.choice(workflow="workbench"))))
        with self.assertRaises(ValueError):
            p.export(*self.args, "A", "one", alternate, self.spec)
        self.assertFalse(alternate.exists())
        self.spec.write_text(json.dumps(plan))
        self.assertEqual(first, self.export())
        p.export(*self.args, "A", "one", alternate, self.spec)
        self.assertEqual(first, p.read_json(alternate / "request.json"))
        self.prepare("B","one","workbench")
        other = dict(plan, prompt="合成样本B", images=["side"], videos=["srcB"], choice=self.choice(ad_id="B", workflow="workbench"))
        self.spec.write_text(json.dumps(other))
        p.export(*self.args, "B", "one", self.root / "other", self.spec)
        self.assertEqual(p.read_json(self.root / "other/manifest.json")["choice"], other["choice"])

    def test_new_catalog_entry_needs_no_code_change_and_recovery_uses_recorded_version(self):
        self.images()
        self.shots("A")
        catalog = self.root / "video_skills.json"
        entry = dict(label="临时测试技能", source="本地测试", version="old", recommend_when="测试新技能")
        plan = dict(self.plan, rehearsal=False, choice=self.choice(workflow="fixture"))
        self.spec.write_text(json.dumps(plan))
        with patch.object(p, "VIDEO_SKILLS", catalog):
            for field in entry:
                catalog.write_text(json.dumps({"fixture": dict(entry, **{field: " "})}))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.export()
            catalog.write_text(json.dumps({"fixture": entry}))
            self.prepare("A","one","fixture")
            first = self.export()
            self.assertIn(entry["label"], first["notes"])
            catalog.write_text(json.dumps({"fixture": dict(entry, version="new")}))
            self.assertEqual(first, self.export())
            plan["choice"]["attempt_id"] = "next"
            self.spec.write_text(json.dumps(plan))
            self.prepare("A","next","fixture")
            self.export("next")
            self.assertEqual(p.read_json(self.root / "next/manifest.json")["video_skill"]["version"], "new")

    def test_missing_other_ad_does_not_block_any_step(self):
        (self.folder / "inputs/srcB.mp4").unlink()
        with self.assertRaises((ValueError, OSError)):
            p.verify(*self.args)
        self.images()
        w.preview(*self.args)
        self.shots("A")
        self.assertEqual(self.export()["videos"], ["asset-srcA.mp4"])
        with self.assertRaises((ValueError, OSError)):
            self.shots("B")

    def test_unreadable_other_ad_metadata_and_receipts(self):
        self.images()
        self.shots("A")
        self.shots("B")
        for name in ("task-results/shotB.json", "tasks/shotB.json", "records/srcB.json"):
            with self.subTest(path=name):
                path = self.folder / name
                original = path.read_bytes()
                try:
                    path.write_text("{")
                    self.assertEqual(self.export()["videos"], ["asset-srcA.mp4"])
                    self.assertEqual(w.next_task(*self.args)["status"], "complete")
                    with self.assertRaises(ValueError):
                        p.verify(*self.args)
                finally:
                    path.write_bytes(original)

    def test_snapshot_only_includes_selected_inputs(self):
        self.images()
        self.shots("A")
        first = self.export()
        manifest = json.loads(base64.b64decode(first["replacement"]["manifest"]))
        self.assertEqual({r["item_id"] for r in manifest["inputs"]}, {"front", "srcA"})
        self.shots("B")
        p.import_file(*self.args, "motion", "motion_reference", self.root / "B.mp4", "B")
        self.assertEqual(self.export(), first)
        for change in ({"videos": ["srcB"]}, {"videos": ["srcA", "motion"]}):
            self.spec.write_text(json.dumps(dict(self.plan, **change)))
            with self.assertRaises(ValueError):
                self.export("bad")
        with self.assertRaises(ValueError):
            timeline.run(*self.args, "A", "srcB", "wrong")

    def test_batch_verify_still_reports_broken_dependencies(self):
        self.images()
        self.shots("A")
        self.shots("B")
        (self.folder / "records/srcB.json").unlink()
        with self.assertRaises((ValueError, OSError)):
            p.verify(*self.args)
        self.assertEqual(self.export()["videos"], ["asset-srcA.mp4"])

    def test_incomplete_export_can_resume_without_changing_other_attempt(self):
        self.images()
        self.shots("A")
        first = self.export()
        out = self.root / "one"
        (out / "request.json").unlink()
        (out / "asset-front.png").unlink()
        self.assertEqual(self.export(), first)
        p.import_file(*self.args, "motion", "motion_reference", self.root / "A.mp4", "A")
        self.spec.write_text(json.dumps(dict(self.plan, videos=["srcA", "motion"])))
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse((out / "asset-motion.mp4").exists())
        self.assertEqual(self.export("two")["videos"], ["asset-srcA.mp4", "asset-motion.mp4"])

    def test_selected_source_and_view_still_require_valid_dependencies(self):
        self.images()
        self.shots("A")
        for file in ("inputs/srcA.mp4", "inputs/front.png", "inputs/product.png",
                     "outputs/shotA.json", "outputs/shotA-frames.json"):
            with self.subTest(file=file):
                path = self.folder / file
                original = path.read_bytes()
                try:
                    path.write_bytes(b"bad")
                    with self.assertRaises(ValueError):
                        self.export()
                finally:
                    path.write_bytes(original)
        self.assertEqual(self.export()["images"], ["asset-front.png"])

    def test_initial_page_required_but_later_damage_is_scoped(self):
        self.images(complete=False)
        self.shots("A")
        with self.assertRaises(ValueError):
            self.export()
        w.receive(*self.args, "page", self.image)
        self.shots("B")
        first = self.export()
        for file in ("outputs/page.png", "outputs/side.png", "inputs/side.png", "inputs/srcB.mp4"):
            (self.folder / file).write_bytes(b"broken")
            with self.subTest(file=file):
                self.assertEqual(self.export(), first)
        with self.assertRaises(ValueError):
            p.verify(*self.args)
        (self.folder / "outputs/front.png").write_bytes(b"broken")
        with self.assertRaises(ValueError):
            self.export("damaged")
