"""只读合成原片，独立核验两种纯图送审、分段和换稿保护。"""

import json
import subprocess
import unittest

import creative_routes as routes
import production as p
import review_proof as proof
import test_scope


class CreativeTests(unittest.TestCase):
    def setUp(self):
        self.t = t = test_scope.ScopeTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.images()
        self.out = t.root / "packages"
        self.raw = t.root / "raw.json"
        self.opts = t.root / "options.json"
        p.write_once(self.opts, dict(model="offline", ratio="9:16", resolution="480p"))

    def prepare(self, method, duration=6, colors=("red",), size=None):
        t = self.t
        copy = method == proof.COPY
        size = size or ("90x160" if copy else "160x90")
        video = t.root / "source.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=white:s=64x64:r=5:d={duration}",
                "-c:v",
                "libx264",
                str(video),
            ],
            check=True,
        )
        record = p.import_file(*t.args, "source", "ad", video, "A")
        choice = t.choice(workflow=method)
        spec = t.root / "choice.json"
        p.write_once(spec, dict(choice=choice, analysis_video="source"))
        p.select_video(*t.args, "A", "one", spec)
        doc = dict(
            workflow=method,
            run_id="draft-01",
            source_sha256=record["sha256"],
            script_confirmed=True,
            images_confirmed=True,
            assets={},
            segments=[],
            shots=[],
        )
        if copy:
            doc.update(market="法国", language="法语", subtitle_language="法语")
        for i, color in enumerate(colors, 1):
            ref = f"photo{i}"
            asset = t.root / (ref + ".png")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color={color}:s={size}",
                    "-frames:v",
                    "1",
                    str(asset),
                ],
                check=True,
            )
            img = p.import_file(*t.args, ref, "reference_image", asset, "A")
            doc["assets"][ref] = dict(
                kind="shot" if copy else "board", description="审过的画面", sha256=img["sha256"]
            )
            end = i * duration * 5 // len(colors)
            shot = {
                k: "无"
                for k in ("画面", "运镜", "动作", "保留", "替换", "画面文字", "字幕", "口播", "中文", "环境音")
            }
            shot.update(素材=ref, end_frame=end, 逐镜提示词="从左侧展示新品。", 口播="original words")
            if copy:
                shot.update(target_voice="Bonjour", target_subtitle="Bienvenue", reason="只供审稿")
            doc["shots"].append(shot)
            doc["segments"].append(
                dict(
                    end_frame=end,
                    images=[ref],
                    seconds=duration // len(colors),
                    prompt="跟随人物动作。",
                    join="开场" if i == 1 else "延续上段松手动作",
                )
            )
        return doc

    def export(self, doc):
        self.raw.write_text(json.dumps(doc, ensure_ascii=False))
        routes.run(*self.t.args, "A", "one", "take", self.raw, self.opts, self.out)
        return p.read_json(self.out / "01/request.json")

    def check(self, req):
        rep = req["replacement"]
        man = proof.decode(rep)
        parts = [req["prompt"], *req["storyboard"]]
        proof.validate(man, rep, req["notes"], parts, "reference")
        self.assertEqual((req["videos"], req["audios"]), ([], []))
        self.assertNotIn("original words", "".join(parts))
        self.assertIn("original words", req["notes"])
        self.assertIn("alyunzhangu/", man["video_skill"]["source"])
        with self.assertRaises(ValueError):
            proof.validate(man, rep, req["notes"], parts + ["extra"], "reference")

    def test_adaptation(self):
        doc = self.prepare(proof.COPY)
        req = self.export(doc)
        self.assertEqual(self.export(doc), req)
        self.check(req)
        self.assertIn("Bonjour", req["storyboard"][0])
        self.assertIn("Bienvenue", req["storyboard"][0])
        self.assertIn("法国", req["prompt"])
        self.assertNotIn("只供审稿", str(req["storyboard"]))
        doc["shots"][0]["target_voice"] = "modification"
        with self.assertRaises(ValueError):
            self.export(doc)

    def test_two_boards(self):
        doc = self.prepare(proof.BOARD, 18, ("red", "blue"))
        first = self.export(doc)
        second = p.read_json(self.out / "02/request.json")
        self.check(first)
        self.check(second)
        self.assertEqual(first["images"], ["asset-photo1.png"])
        self.assertEqual(second["images"], ["asset-photo2.png"])
        self.assertNotEqual(first["replacement"]["attempt_id"], second["replacement"]["attempt_id"])
        self.assertIn("0.00–9.00", second["storyboard"][0])
        self.assertEqual(second["seconds"], 9)
        self.assertIn("延续上段松手动作", second["prompt"])

    def test_unapproved_or_wrong_inputs(self):
        doc = self.prepare(proof.COPY)
        for bad in [
            dict(images_confirmed=False),
            dict(script_confirmed=False),
            dict(workflow=proof.BOARD),
            dict(source_sha256="x"),
            dict(videos=["source"]),
            dict(market=""),
            dict(audios=["a"]),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.export(dict(doc, **bad))
        doc["shots"][0]["target_voice"] = "Only $19"
        with self.assertRaises(ValueError):
            self.export(doc)
        self.assertFalse(self.out.exists())

    def test_no_mixed_boards_or_bad_cut(self):
        doc = self.prepare(proof.BOARD, 18, ("red", "blue"))
        for key, value in [("images", ["photo2"]), ("end_frame", 40), ("seconds", 1)]:
            seg = dict(doc["segments"][0], **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.export(dict(doc, segments=[seg, doc["segments"][1]]))
        doc["assets"]["photo2"]["sha256"] = "a" * 64
        with self.assertRaises(ValueError):
            self.export(doc)
        self.assertFalse(self.out.exists())

    def test_price_and_duration_rejected_before_locking_attempt(self):
        doc = self.prepare(proof.COPY)
        doc["shots"][0]["target_voice"] = "Only 19 dollars"
        for evidence in ("无", "待核", ""):
            with self.assertRaisesRegex(ValueError, "价格|报价"):
                self.export(dict(doc, price_evidence=evidence))
        doc["price_evidence"] = "用户确认的当地单件含税价"
        for seconds in (3, 31):
            with self.assertRaises(ValueError):
                self.export(dict(doc, segments=[dict(doc["segments"][0], seconds=seconds)]))
        self.check(self.export(doc))

    def test_parameters_must_match(self):
        doc = self.prepare(proof.BOARD, 18, ("red", "blue"))
        first = self.export(doc)
        second = p.read_json(self.out / "02/request.json")
        for i, request in enumerate((first, second)):
            m = proof.decode(request["replacement"])
            self.assertEqual(proof.prior_attempt(m), None if i == 0 else first["replacement"]["attempt_id"])
            proof.check_settings(m, request)
            for field, val in [("seconds", 6), ("ratio", "1:1"), ("resolution", "720p"), ("model", "x")]:
                with self.assertRaises(ValueError):
                    proof.check_settings(m, {**request, field: val})

    def test_landscape_board_required(self):
        with self.assertRaises(ValueError):
            self.export(self.prepare(proof.BOARD, size="90x160"))

    def test_refuse_oversize_source(self):
        with self.assertRaises(ValueError):
            self.export(self.prepare(proof.BOARD, 32, ("red", "blue")))
