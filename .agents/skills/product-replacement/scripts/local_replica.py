"""本地-爆款复刻。复用已登记的原片和定稿图，生成待审文件，绝不提交任务。"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

import production as p
import review_proof as proof
import timeline


def extract(path, directory):
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        dst = Path(tmp) / "source.mp3"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
                        "-vn", "-c:a", "libmp3lame", "-b:a", "192k", str(dst)], check=True)
        return dst.read_bytes()


def verify_audio(folder, source, audio, seconds):
    if audio.get("derived_from") != source["item_id"] or audio["ad_id"] != source["ad_id"]:
        raise ValueError("送审音轨必须取自本广告分析原片")
    if p.digest(extract(folder / source["path"], folder)) != audio["sha256"]:
        raise ValueError("音轨与分析原片的重新提取结果不同")
    check_duration(folder / audio["path"], seconds)


def check_duration(path, seconds):
    duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                              "-of", "csv=p=0", str(path)]))
    if not 0 < duration <= seconds:
        raise ValueError("请将输出时长设为能容纳完整 MP3 的整秒数，不要裁剪原声")


def run(root, batch, ad, attempt, task_id, original, options, out):
    folder = Path(root) / "batches" / p.ident(batch)
    choice_path = folder / "choices" / p.ident(ad) / (p.ident(attempt) + ".json")
    selected = p.read_object(p.no_symlinks(choice_path))
    if not proof.local(selected):
        raise ValueError("本次选择不是本地-爆款复刻")
    src = selected["analysis_video"]
    info = p.verify_inputs(root, batch, [src], ad)
    scope = dict(project_id=info["project"]["project_id"], batch_id=batch, ad_id=ad, attempt_id=attempt)
    proof.chosen(scope, selected["choice"])
    source, = info["inputs"]
    if source["role"] != "ad" or source["sha256"] != selected["source_sha256"]:
        raise ValueError("本次选择与分析原片不符")
    params = p.read_object(p.no_symlinks(options))
    required = {"model", "seconds", "ratio", "resolution"}
    if (not required <= set(params) <= required | {"title", "max_cny"}
            or type(params["seconds"]) is not int or params["seconds"] <= 0
            or not all(proof.filled(params[k]) for k in required - {"seconds"})):
        raise ValueError("仅填写本次模型、时长、比例、分辨率、标题及人民币上限")
    raw = p.no_symlinks(original).read_bytes()
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=proof.distinct)
    receipt = timeline.run(root, batch, ad, src, task_id)
    clock = p.read_json(p.no_symlinks(receipt["timeline"]))
    if not clock["audio"] or params["seconds"] < clock["seconds"]:
        raise ValueError("分析原片须有原声，输出时长须覆盖全片")
    if not isinstance(doc, dict) or not isinstance(doc.get("shots"), list):
        raise ValueError("原稿缺少分镜")
    proof.build_shots(clock, doc["shots"])
    views = proof.local_board(doc, clock["cut_candidates"])
    proof.model_prompt(doc["prompt"], views, doc["images"])
    proof.model_shots(clock, doc["shots"], doc["images"])
    refs = p.verify_inputs(root, batch, doc["images"], ad)["inputs"]
    if not all(r["role"] == "reference_image" for r in refs):
        raise ValueError("请选择本批第一步的商品定稿图")
    audio_id = "audio-" + p.digest(json.dumps([ad, src, source["sha256"]]).encode())
    audio_file = folder / "outputs" / (audio_id + ".mp3")
    p.save_bytes(audio_file, extract(folder / source["path"], folder))
    check_duration(audio_file, params["seconds"])
    audio = p.import_file(root, batch, audio_id, "audio", audio_file, ad, derived_from=src)
    files = dict(images=doc["images"], videos=[], audios=[audio_id])
    work = folder / "local-replica" / ad / attempt
    p.save_bytes(work / "original.json", raw)
    draft = dict(selected, **files, prompt=doc["prompt"], shots=doc["shots"],
                 run_id="local-" + p.digest(json.dumps(scope,sort_keys=True).encode()),
                 original_sha256=p.digest(raw), audio_sha256=audio["sha256"])
    p.write_once(work / "draft.json", draft)
    timeline.run(root, batch, ad, src, task_id, draft=work / "draft.json", original=work / "original.json")
    plan = dict(params, **files, mode="reference", choice=selected["choice"],
                analysis_video=src, prompt=doc["prompt"])
    p.write_once(work / "plan.json", plan)
    result = p.export(root, batch, ad, attempt, out, work / "plan.json")
    return dict(plan=result["plan"], manifest=result["manifest"], shots=len(doc["shots"]),
                images=len(refs), audios=1, videos=0, status="已制稿，未提交生成")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "batch", "ad", "attempt", "task_id", "original", "options", "out"):
        parser.add_argument(arg)
    try:
        print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
