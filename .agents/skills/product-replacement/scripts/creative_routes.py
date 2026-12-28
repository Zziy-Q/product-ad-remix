"""从已审的跨境逐镜稿或分段故事板制稿，只写本地待审包。"""

import argparse
import json
import math
from pathlib import Path
import subprocess

import production as p
import review_proof as proof
from review_proof import require
import timeline


def check_images(root, batch, folder, config, records, assets, ad):
    views = {v["id"] for v in config["views"]}
    for item in config["views"] + config["pages"]:
        state = p.task_status(root, batch, item["id"])
        require(state["status"] == "completed", "请先核对本批定稿图和页面成套产物")
        if item["id"] in assets:
            require(
                item["id"] in views
                and assets[item["id"]]["kind"] == "product"
                and state["sha256"] == records[item["id"]]["sha256"],
                "商品图不符，页面图不能作分镜图",
            )
    for name, asset in assets.items():
        row = records[name]
        require(row["role"] == "reference_image" and row["sha256"] == asset["sha256"], "图片与已审原件不符")
        if asset["kind"] == "product":
            require(name in views, "商品图必须使用第一步的定稿编号")
            continue
        require(row["ad_id"] == ad, "制稿图片或人物图必须属于本条广告")
        path = folder / row["path"]
        require(path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}, "请提供可送审的单张图片")
        data = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-count_frames",
                "-show_entries",
                "stream=codec_type,width,height,nb_read_frames",
                "-of",
                "json",
                str(path),
            ]
        )
        streams = json.loads(data)["streams"]
        require(len(streams) == 1 and streams[0].get("nb_read_frames") == "1", "每个图号只接收一张静态图")
        w, h = streams[0]["width"], streams[0]["height"]
        if asset["kind"] == "shot":
            require(0 < w < h, "跨境分镜应为独立竖图，不使用新旧对照总图")
        elif asset["kind"] == "board":
            require(h > 0 and abs(w / h - 16 / 9) < 0.02, "请为每段提供一张 16:9 横版故事板")


def run(root, batch, ad, attempt, task_id, original, options, out):
    folder = Path(root) / "batches" / p.ident(batch)
    choice_file = folder / "choices" / p.ident(ad) / (p.ident(attempt) + ".json")
    selected = p.read_object(p.no_symlinks(choice_file))
    require(proof.creative(selected), "请先选择跨境口播与字幕改编或分段故事板复刻")
    proof.check_catalog(selected)
    src = selected["analysis_video"]
    data = p.no_symlinks(original).read_bytes()
    raw = json.loads(data.decode("utf-8"), object_pairs_hook=proof.distinct)
    options = p.read_object(p.no_symlinks(options))
    keys = ("model", "ratio", "resolution")
    require(
        set(keys) <= set(options) <= set(keys) | {"title", "max_cny"}
        and all(proof.filled(options[k]) for k in keys),
        "只填渠道模型、画幅、分辨率，可加标题和每段人民币上限",
    )
    if "max_cny" in options:
        amount = float(str(options["max_cny"]))
        require(math.isfinite(amount) and amount >= 0, "每段预算上限须为有限非负数")
    receipt = timeline.run(root, batch, ad, src, task_id)
    clock = p.read_object(p.no_symlinks(receipt["timeline"]))
    plans = proof.approved_script(raw, selected["choice"]["workflow"], clock)
    info = p.verify_inputs(root, batch, [src, *raw["assets"]], ad)
    rows = {r["item_id"]: r for r in info["inputs"]}
    parent = dict(project_id=info["project"]["project_id"], batch_id=batch, ad_id=ad, attempt_id=attempt)
    proof.chosen(parent, selected["choice"])
    require(
        rows[src]["role"] == "ad"
        and rows[src]["ad_id"] == ad
        and rows[src]["sha256"] == clock["source"] == selected["source_sha256"] == raw["source_sha256"],
        "分析原片与本次选择或制稿记录不一致",
    )
    cfg = p.read_object(p.no_symlinks(folder / "workflow.json"))
    check_images(root, batch, folder, cfg, rows, raw["assets"], ad)
    boundaries = [0] + [shot["end_frame"] for shot in raw["shots"]]
    timing = dict(
        frames=clock["frames"],
        cut_candidates=clock["cut_candidates"],
        timestamps={str(n): clock["timestamps"][n] for n in boundaries},
    )
    packages = []
    for i, part in enumerate(plans, 1):
        scope = dict(parent, attempt_id=proof.part_attempt(attempt, i, len(plans)))
        selection = dict(
            choice=dict(selected["choice"], attempt_id=scope["attempt_id"]), video_skill=selected["video_skill"]
        )
        draft = dict(
            selection,
            original=data.decode("utf-8"),
            original_sha256=p.digest(data),
            source_sha256=clock["source"],
            settings={k: options[k] for k in keys},
            run_id=raw["run_id"],
            parent_attempt=attempt,
            part=i,
            analysis_video=src,
            shots=part["shots"],
            prompt=part["prompt"],
            images=part["images"],
            videos=[],
            audios=[],
        )
        notes = proof.heading(selection) + "\n\n" + part["notes"]
        parts = [part["prompt"], *part["storyboard"]]
        sources = {
            g: [{k: rows[j][k] for k in ("sha256", "role", "source")} for j in draft[g]] for g in proof.MEDIA
        }
        manifest = dict(
            schema=1,
            project=info["project"],
            batch=info["batch"],
            **selection,
            timing=timing,
            views=part["views"],
            inputs=[rows[j] for j in [src, *part["images"]]],
            draft=draft,
            draft_binding=proof.binding(draft, sources, notes, parts),
        )
        require(len(json.dumps(manifest, ensure_ascii=False, indent=2).encode()) < 1000000, "原稿超过送审上限")
        proof.validate(manifest, dict(scope, sources=sources), notes, parts, "reference")
        spec = dict(
            options,
            mode="reference",
            images=part["images"],
            videos=[],
            audios=[],
            notes=notes,
            prompt=part["prompt"],
            storyboard=part["storyboard"],
            seconds=part["seconds"],
        )
        require(
            len(notes) <= 30000 and len("-".join(scope[k] for k in ("batch_id", "ad_id", "attempt_id"))) <= 50,
            "请缩短批次、广告和尝试编号或核对说明",
        )
        proof.check_settings(manifest, spec)
        packages.append((scope, manifest, spec))

    # 整份原稿与尝试号一起锁定。断点恢复时不得混用另一份稿、模型参数或图片。
    work = folder / "creative" / ad / attempt
    record = dict(selected, run_id=raw["run_id"], original_sha256=p.digest(data), options=options)
    link = p.draft_link(task_id, record)
    destination = folder / "drafts" / ad / (attempt + ".json")
    if destination.exists():
        require(p.read_object(p.no_symlinks(destination)) == link, "本次原稿或参数已变，请换尝试号")
    p.write_once(p.run_path(folder, record), link)
    p.write_once(destination, link)
    p.save_bytes(work / "original.json", data)
    task = folder / "outputs" / (p.ident(task_id) + ".json")
    p.write_once(
        task, dict(record, shots=raw["shots"], clock_sha256=p.digest(Path(receipt["timeline"]).read_bytes()))
    )
    require(p.complete_task(root, batch, task_id, task)["status"] == "completed", "分镜任务失效")
    paths = []
    for index, (scope, manifest, spec) in enumerate(packages, 1):
        result = p.write_package(folder, Path(out) / f"{index:02d}", scope, manifest, spec)
        paths.append(result["plan"])
    return dict(status="仅已制稿，未提交。逐段送审，前段收片后再送下一段。", plans=paths)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "batch", "ad", "attempt", "task_id", "original", "options", "out"):
        parser.add_argument(arg)
    try:
        print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False, indent=2))
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        AttributeError,
        IndexError,
        subprocess.SubprocessError,
    ) as exc:
        parser.error(str(exc))
