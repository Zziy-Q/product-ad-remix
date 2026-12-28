"""从编辑源视频建立逐帧时间线和逐镜提示词。镜头语义由本次审片填写。"""
import argparse
import json
import math
import re
import subprocess
from decimal import Decimal
from pathlib import Path

import production as p
import review_proof as proof
from review_proof import build_shots, model_shots


def inspect_video(path):
    scores = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
        "-map", "0:v:0", "-map", "0:a?", "-vf",
        "select='gte(scene,0)',metadata=print:key=lavfi.scene_score:file=-",
        "-f", "null", "-"], text=True)
    # A large inter-frame change suggests a cut. A moving hand can also cause one.
    cuts = [int(n) for n, value in re.findall(
        r"frame:(\d+)[^\n]*\nlavfi\.scene_score=([0-9.]+)", scores)
        if int(n) > 0 and float(value) > 0.20]
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-show_frames", "-show_streams",
                                   "-show_entries", "frame=media_type,best_effort_timestamp_time,duration_time,pkt_duration_time:stream=codec_type,duration",
                                   "-of", "json", str(path)])
    data = json.loads(raw)
    frames = [f for f in data["frames"] if f["media_type"] == "video"]
    if not frames:
        raise ValueError("未读取到视频帧")
    times = [Decimal(f["best_effort_timestamp_time"]) for f in frames]
    origin = times[0]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("时间戳不连续，需复核原片")
    last = frames[-1]
    duration = last.get("duration_time") or last.get("pkt_duration_time")
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    end = times[-1] - origin + Decimal(duration) if duration else Decimal(video["duration"])
    if end <= times[-1] - origin:
        raise ValueError("无法确定末帧结束时间")
    return {"timestamps": [str(t - origin) for t in times] + [str(end)],
            "audio": any(s["codec_type"] == "audio" for s in data["streams"]),
            "frames": len(frames), "seconds": math.ceil(end), "cut_candidates": cuts}


def unmarked_cuts(clock, shots):
    boundaries = {shot["end_frame"] for shot in shots}
    return [n for n in clock.get("cut_candidates", []) if n not in boundaries]


def intake(root, batch, ad, source_id, draft, original):
    if not draft or not original:
        raise ValueError("正式制稿需同时提供制稿记录和所选工具原稿")
    data = p.read_object(p.no_symlinks(draft))
    expected = {"choice", "video_skill", "run_id", "original_sha256", "source_sha256", "prompt", "shots", *proof.MEDIA}
    if isinstance(data.get("choice"), dict) and proof.local(data):
        expected.update(("analysis_video", "audio_sha256"))
    if set(data) != expected or not isinstance(data["choice"], dict):
        raise ValueError("制稿记录字段不完整或多余")
    attempt = p.ident(data["choice"].get("attempt_id"))
    folder = Path(root) / "batches" / p.ident(batch)
    record = folder / "choices" / p.ident(ad) / (attempt + ".json")
    if not record.is_file():
        raise ValueError("请在制稿前登记本次视频分析技能选择")
    ids = []
    for group in proof.MEDIA:
        if not isinstance(data[group], list):
            raise ValueError("素材编号需按上传顺序列出")
        ids.extend(data[group])
    if p.source_id(data) != source_id:
        raise ValueError("制稿原片与广告不符")
    if proof.local(data):
        ids.append(source_id)
    info = p.verify_inputs(root, batch, ids, ad)
    scope = dict(project_id=info["project"]["project_id"], batch_id=batch, ad_id=ad, attempt_id=attempt)
    selection = p.video_selection(record, scope, data["choice"])
    expected_record = dict(selection, source_sha256=data["source_sha256"])
    if proof.local(data):
        expected_record["analysis_video"] = source_id
    if p.read_object(p.no_symlinks(record)) != expected_record:
        raise ValueError("制稿源视频与选择记录不符")
    data["original"] = p.no_symlinks(original).read_bytes().decode("utf-8")
    inputs = {item["item_id"]: item for item in info["inputs"]}
    if inputs[source_id]["sha256"] != data["source_sha256"]:
        raise ValueError("登记素材与本次原片不符")
    proof.check_draft(data, selection, {g:[inputs[i] for i in data[g]] for g in proof.MEDIA})
    return data


def run(root, batch, ad, source_id, task_id, notes=None, draft=None, original=None):
    folder = Path(root) / "batches" / p.ident(batch)
    record, = p.verify_inputs(root, batch, [source_id], ad)["inputs"]
    if record["ad_id"] != ad or record["role"] not in {"ad", "revision_video"}:
        raise ValueError("编辑源视频与广告不一致")
    if notes and (draft or original):
        raise ValueError("正式制稿使用技能原稿及其分镜，不能再拼接另一份分镜")
    receipt = intake(root, batch, ad, source_id, draft, original) if draft or original else None
    task = p.define_task(root, batch, task_id, "shot_list", ["input:" + source_id], "逐镜拆解", ad)
    outputs = folder / "outputs"
    clock = outputs / (task_id + "-frames.json")
    if not clock.exists():
        p.write_once(clock, {"source": record["sha256"], **inspect_video(folder / record["path"])})
    info = p.read_json(clock)
    if info["source"] != record["sha256"]:
        raise ValueError("时间线与原片不一致")
    if notes is None and receipt is None:
        return {"frames": info["frames"], "seconds": info["seconds"], "audio": info["audio"],
                "timeline": str(clock), "status": task["status"],
                "cut_candidates": info.get("cut_candidates")}
    shots = receipt["shots"] if receipt else p.read_json(notes)
    lines = build_shots(info, shots)
    target = outputs / (task_id + ".json")
    result = {"source": record["sha256"], "frames": info["frames"], "seconds": info["seconds"],
              "storyboard": lines, "clock_sha256": p.digest(clock.read_bytes()), "shots": shots}
    if receipt:
        model_shots(info, shots, receipt["images"])
        if proof.local(receipt):
            proof.local_board(json.loads(receipt["original"]), info["cut_candidates"])
        result["draft"] = receipt
        link = p.draft_link(task_id, receipt)
        dest = folder / "drafts" / ad / (receipt["choice"]["attempt_id"] + ".json")
        if target.exists() and p.read_json(p.no_symlinks(target)) != result:
            raise ValueError("分镜任务已有其他产物，请使用新的任务编号")
        if dest.exists() and p.read_object(p.no_symlinks(dest)) != link:
            raise ValueError("本次尝试已有其他制稿记录")
        p.write_once(p.run_path(folder, receipt), link)
    p.write_once(target, result)
    p.complete_task(root, batch, task_id, target)
    if receipt:
        p.write_once(dest, link)
    return {"file": str(target), "shots": len(lines), "seconds": info["seconds"],
            "unmarked_cuts": unmarked_cuts(info, shots) if "cut_candidates" in info else None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "batch", "ad", "source_id", "task_id"):
        parser.add_argument(arg)
    parser.add_argument("--notes")
    parser.add_argument("--draft")
    parser.add_argument("--original")
    print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False))
