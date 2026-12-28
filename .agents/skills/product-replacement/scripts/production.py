#!/usr/bin/env python3
"""商品换款的本地项目与批次清单。此工具不调用生成服务。"""
import argparse
import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import uuid

from pathlib import Path

import review_proof as proof

KINDS = {"first", "revision", "retest"}
ROLES = {"landing", "product", "ad", "revision_video", "motion_reference", "reference_image", "audio"}
ORIGINAL = {"landing", "product", "ad"}
TASK_KINDS = {"product_view", "page_image", "shot_list"}
VIDEO_SKILLS = proof.CATALOG
ALL_ADS = object()
ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def ident(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("编号仅允许字母、数字、下划线和连字符")
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def no_symlinks(path):
    path = Path(os.path.abspath(path))
    for p in (path, *path.parents):
        if stat.S_ISLNK(os.lstat(p).st_mode):
            raise ValueError("素材路径不得包含软链")
    if not path.is_file():
        raise ValueError("素材必须为普通文件")
    return path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_once(path, data):
    save_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def save_bytes(path, raw):
    """写完后再发布文件。中断或并发重试不能留下同名半成品或覆盖已有版本。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / path.name
            staged.write_bytes(raw)
            try:
                os.link(staged, path)
                return
            except FileExistsError:
                pass
    if no_symlinks(path).read_bytes() != raw:
        raise ValueError("已有不同记录，不能覆盖")


def create_project(root, name, variant):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    record = root / "project.json"
    if record.exists():
        value = read_json(record)
        if value["name"] != name or value["variant"] != variant:
            raise ValueError("项目已存在且名称或变体不同")
        return value
    project_id = uuid.uuid4().hex
    value = {"schema": 1, "project_id": project_id,
             "canvas_project": "product-replacement-" + project_id,
             "name": name, "variant": variant}
    write_once(record, value)
    return value


def create_batch(root, batch_id, kind):
    root = Path(root)
    project = read_json(root / "project.json")
    ident(batch_id)
    if kind not in KINDS:
        raise ValueError("未知批次类型")
    path = root / "batches" / batch_id / "batch.json"
    value = {"schema": 1, "project_id": project["project_id"],
             "batch_id": batch_id, "kind": kind}
    write_once(path, value)
    return value


def import_file(root, batch_id, item_id, role, source, ad_id=None, *, derived_from=None):
    root = Path(root)
    ident(batch_id)
    ident(item_id)
    batch_dir = root / "batches" / batch_id
    batch = read_json(batch_dir / "batch.json")
    if derived_from is not None:
        original = verified_record(batch_dir, derived_from, ad_id)
        if (role != "audio" or original["role"] != "ad" or original["ad_id"] != ad_id
                or Path(source).absolute() != (batch_dir / "outputs" / (item_id + ".mp3")).absolute()):
            raise ValueError("本地音轨必须从本广告原片提取")
    if role not in ROLES or (batch["kind"] == "retest" and role not in ORIGINAL | {"reference_image"}
                             and derived_from is None):
        raise ValueError("此批次不允许该素材用途")
    if role == "revision_video" and batch["kind"] != "revision":
        raise ValueError("仅指定返修可使用用户指定的旧版视频")
    if role == "ad" and batch["kind"] == "revision":
        raise ValueError("指定返修应登记用户点名的完整版本")
    if role in {"ad", "revision_video", "motion_reference"} and not ad_id:
        raise ValueError("视频须指定广告编号")
    if ad_id:
        ident(ad_id)
    path = no_symlinks(source)
    if batch["kind"] == "retest" and role == "reference_image":
        outputs = (batch_dir / "outputs").resolve()
        if not path.is_relative_to(outputs):
            raise ValueError("复测参考图须来自本批 outputs 目录")
    content = path.read_bytes()
    checksum = digest(content)
    suffix = path.suffix.lower()
    if suffix and not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
        raise ValueError("文件后缀无效")
    target = batch_dir / "inputs" / (item_id + suffix)
    record = batch_dir / "records" / (item_id + ".json")
    value = {"item_id": item_id, "role": role, "ad_id": ad_id,
             "source": str(path), "sha256": checksum,
             "path": str(target.relative_to(batch_dir))}
    if derived_from is not None:
        value.update(derived_from=derived_from, source_sha256=original["sha256"])
    if record.exists():
        if read_json(record) != value or not target.is_file() or digest(target.read_bytes()) != checksum:
            raise ValueError("编号已绑定其他素材或素材已变更")
        return value
    save_bytes(target, content)
    write_once(record, value)
    return value


def metadata(directory):
    """只发现候选编号。选中后必须按编号重读校验，整批 verify 直接逐档核查。"""
    for file in sorted(directory.glob("*.json")):
        try:
            data = read_json(no_symlinks(file))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            yield file.stem, data


def verified_record(folder, item_id, ad_id):
    value = read_json(no_symlinks(folder / "records" / (ident(item_id) + ".json")))
    if value["item_id"] != item_id or value["role"] not in ROLES:
        raise ValueError(f"素材登记不一致：{item_id}")
    if ad_id is not ALL_ADS and value["ad_id"] and value["ad_id"] != ad_id:
        raise ValueError(f"素材属于其他广告：{item_id}")
    if value["role"] in {"ad", "revision_video", "motion_reference"} and not value["ad_id"]:
        raise ValueError(f"视频未绑定广告：{item_id}")
    path = Path(value["path"])
    if path.parent != Path("inputs") or path.stem != item_id:
        raise ValueError(f"素材路径与编号不一致：{item_id}")
    if digest(no_symlinks(folder / path).read_bytes()) != value["sha256"]:
        raise ValueError(f"已归档素材校验失败：{item_id}")
    return value


def verify_inputs(root, batch_id, item_ids, ad_id=None):
    root = Path(root)
    project = read_json(root / "project.json")
    batch_dir = root / "batches" / ident(batch_id)
    batch = read_json(batch_dir / "batch.json")
    if batch["project_id"] != project["project_id"] or batch["batch_id"] != batch_id:
        raise ValueError("批次与项目不一致")
    records = []
    for item_id in item_ids:
        value = verified_record(batch_dir, item_id, ad_id)
        if value["role"] == "audio" and "derived_from" in value:
            src = verified_record(batch_dir, value["derived_from"], ad_id)
            if (src["role"] != "ad" or src["ad_id"] != value["ad_id"]
                    or src["sha256"] != value["source_sha256"]
                    or no_symlinks(value["source"]) != (batch_dir / "outputs" / (item_id + ".mp3")).absolute()
                    or digest(Path(value["source"]).read_bytes()) != value["sha256"]):
                raise ValueError("本地提取音频与原片不符")
        elif batch["kind"] == "retest" and value["role"] not in ORIGINAL | {"reference_image"}:
            raise ValueError("复测批次包含不允许的素材")
        if batch["kind"] == "retest" and value["role"] == "reference_image":
            origin = no_symlinks(value["source"])
            if not origin.is_relative_to((batch_dir / "outputs").resolve()) or digest(origin.read_bytes()) != value["sha256"]:
                raise ValueError("复测参考图来源不属于本批 outputs")
        records.append(value)
    return {"project": project, "batch": batch, "inputs": records}


def verify(root, batch_id):
    folder = Path(root) / "batches" / ident(batch_id)
    items = [path.stem for path in sorted((folder / "records").glob("*.json"))]
    info = verify_inputs(root, batch_id, items, ALL_ADS)
    batch = info["batch"]
    tasks = {path.stem for path in (folder / "tasks").glob("*.json")}
    receipts = {path.stem for path in (folder / "task-results").glob("*.json")}
    for name in sorted(tasks | receipts):
        state = task_status(root, batch_id, name)
        if (state["status"] == "stale" or (name in receipts and state["status"] != "completed")
                or any(dep.startswith("input:") for dep in state.get("blocked", []))):
            raise ValueError(f"任务产物或依赖已变化：{name}")
    present = {r["role"] for r in info["inputs"]}
    required = {"product", "landing", "ad"} if batch["kind"] != "revision" else {"product", "revision_video"}
    return {**info,
            "missing_roles": sorted(required - present),
            "access_isolation": "未建立操作系统限读环境"}


def task_status(root, batch_id, task_id, visiting=None):
    batch_dir = Path(root) / "batches" / ident(batch_id)
    task_id = ident(task_id)
    task = read_json(no_symlinks(batch_dir / "tasks" / (task_id + ".json")))
    if task["task_id"] != task_id or task["kind"] not in TASK_KINDS or not task["dependencies"]:
        raise ValueError(f"任务登记不一致：{task_id}")
    visiting = set() if visiting is None else set(visiting)
    if task_id in visiting:
        raise ValueError("任务依赖存在循环")
    visiting.add(task_id)
    current, blocked = {}, []
    for dep in task["dependencies"]:
        kind, _, name = dep.partition(":")
        ident(name)
        if kind == "input":
            try:
                record = verified_record(batch_dir, name, task["ad_id"])
            except (ValueError, OSError):
                blocked.append(dep)
            else:
                current[dep] = record["sha256"]
        elif kind == "task":
            result = task_status(root, batch_id, name, visiting)
            if result["task"]["ad_id"] not in (None, task["ad_id"]):
                raise ValueError("依赖属于其他广告")
            if result["status"] != "completed":
                blocked.append(dep)
            else:
                current[dep] = result["sha256"]
        else:
            raise ValueError("未知依赖类型")
    receipt = batch_dir / "task-results" / (task_id + ".json")
    if blocked:
        return {"task": task, "status": "blocked", "blocked": blocked}
    if not receipt.exists():
        return {"task": task, "status": "pending", "dependencies": current}
    result = read_json(no_symlinks(receipt))
    if result["dependencies"] != current:
        return {"task": task, "status": "stale", "reason": "依赖已变化"}
    try:
        output = no_symlinks(batch_dir / result["path"])
        if not output.is_relative_to((batch_dir / "outputs").resolve()) or digest(output.read_bytes()) != result["sha256"]:
            raise ValueError("产物已变化")
    except (OSError, ValueError):
        return {"task": task, "status": "stale", "reason": "产物缺失或发生变化"}
    return {"task": task, "status": "completed", "sha256": result["sha256"], "path": str(output)}


def define_task(root, batch_id, task_id, kind, dependencies, description, ad_id=None):
    batch_dir = Path(root) / "batches" / ident(batch_id)
    read_json(batch_dir / "batch.json")
    ident(task_id)
    if kind not in TASK_KINDS or not description.strip() or not dependencies:
        raise ValueError("任务类型、描述及依赖必填")
    if kind == "shot_list" and not ad_id:
        raise ValueError("分镜任务须指定广告编号")
    if ad_id:
        ident(ad_id)
    if len(dependencies) != len(set(dependencies)):
        raise ValueError("依赖不得重复")
    input_roles, task_kinds = set(), set()
    for dep in dependencies:
        dep_type, _, name = dep.partition(":")
        ident(name)
        if dep_type == "input":
            record = read_json(batch_dir / "records" / (name + ".json"))
            input_roles.add(record["role"])
            if record.get("ad_id") and record["ad_id"] != ad_id:
                raise ValueError("依赖属于其他广告")
        elif dep_type == "task":
            prior = read_json(batch_dir / "tasks" / (name + ".json"))
            task_kinds.add(prior["kind"])
            if prior.get("ad_id") and prior["ad_id"] != ad_id:
                raise ValueError("依赖属于其他广告")
        else:
            raise ValueError("依赖须使用 input:编号 或 task:编号")
    if kind == "product_view" and "product" not in input_roles:
        raise ValueError("产品参考图须依赖商品实物资料")
    if kind == "page_image" and ("landing" not in input_roles or "product_view" not in task_kinds):
        raise ValueError("页面换款图须依赖原站图片和产品参考图任务")
    if kind == "shot_list" and not input_roles.intersection({"ad", "revision_video"}):
        raise ValueError("分镜须依赖当前广告的编辑源视频")
    value = {"task_id": task_id, "kind": kind, "description": description,
             "ad_id": ad_id, "dependencies": dependencies}
    write_once(batch_dir / "tasks" / (task_id + ".json"), value)
    return task_status(root, batch_id, task_id)


def complete_task(root, batch_id, task_id, source):
    batch_dir = Path(root) / "batches" / ident(batch_id)
    state = task_status(root, batch_id, task_id)
    if state["status"] == "completed":
        output = no_symlinks(source)
        if str(output) != state["path"] or digest(output.read_bytes()) != state["sha256"]:
            raise ValueError("该任务已绑定其他产物")
        return state
    if state["status"] != "pending":
        raise ValueError("任务依赖未完成或产物已失效，请检查状态")
    output = no_symlinks(source)
    if not output.is_relative_to((batch_dir / "outputs").resolve()):
        raise ValueError("产物必须在本批 outputs 目录")
    task = state["task"]
    if task["kind"] in {"product_view", "page_image"}:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(output),
                        "-f", "null", "-"], check=True, timeout=90, capture_output=True)
    else:
        if not output.read_text(encoding="utf-8").strip():
            raise ValueError("分镜文件不能为空")
    result = {"path": str(output.relative_to(batch_dir.resolve())),
              "sha256": digest(output.read_bytes()), "dependencies": state["dependencies"]}
    write_once(batch_dir / "task-results" / (task_id + ".json"), result)
    return task_status(root, batch_id, task_id)


def export_tasks(root, batch_id, ad_id, spec, records, config, src_id, task_id=None):
    folder = Path(root) / "batches" / batch_id
    source = "input:" + src_id
    views = {records[item]["source"]: item for item in spec["images"]}
    shots, matched = [], set()
    for name, task in metadata(folder / "tasks"):
        if task.get("kind") == "shot_list" and task.get("ad_id") == ad_id:
            if task_id is not None and name != task_id:
                continue
            if source in task.get("dependencies", []):
                state = task_status(root, batch_id, name)
                if state["status"] == "completed":
                    if task_id is None and config is not None and state["path"].endswith(".json"):
                        if "draft" in read_object(state["path"]):
                            continue
                    shots.append(state)
        elif task.get("kind") == "product_view" and task.get("ad_id") in (None, ad_id):
            if config is not None and name not in spec["images"]:
                continue
            receipt = folder / "task-results" / (name + ".json")
            try:
                output = folder / read_json(no_symlinks(receipt))["path"]
            except (KeyError, TypeError, OSError, ValueError):
                continue
            item = views.get(str(output.absolute()))
            if not item or (config is not None and item != name):
                continue
            state = task_status(root, batch_id, name)
            if state["status"] == "completed" and state["sha256"] == records[item]["sha256"]:
                matched.add(item)
    if not shots:
        raise ValueError("当前广告没有对应编辑源视频的已完成分镜任务")
    if set(spec["images"]) != matched:
        raise ValueError("参考图没有同批已完成的产物记录")
    return shots


def read_object(path):
    """计划和技能配置不接受重复字段，以免 JSON 后一项覆盖前一项。"""
    value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=proof.distinct)
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象")
    return value


def source_id(plan):
    choice = plan.get("choice")
    videos = plan.get("videos", [])
    if isinstance(choice, dict) and (proof.local(plan) or proof.creative(plan)):
        if videos != [] or plan.get("mode", "reference") != "reference" or plan.get("rehearsal"):
            raise ValueError("本地制稿不发送视频，只支持参考生成和本次正式制稿记录")
        return ident(plan.get("analysis_video"))
    if "analysis_video" in plan or not isinstance(videos, list) or not videos:
        raise ValueError("须指定本广告的编辑源视频")
    return ident(videos[0])


def video_selection(record, scope, choice):
    method = proof.chosen(scope, choice)
    if record is not None and record.exists():
        saved = read_object(no_symlinks(record))
        if saved.get("choice") != choice or saved["choice"].get("confirmed") is not True:
            raise ValueError("本次已选定视频分析技能，改选请使用新尝试号")
        skill = proof.snapshot(saved.get("video_skill"))
    else:
        catalog = read_object(no_symlinks(VIDEO_SKILLS))
        skills = {ident(key): proof.snapshot(value, catalog=True) for key, value in catalog.items()}
        if method not in skills:
            raise ValueError("请选择已登记的视频分析技能。" + "、".join(proof.display_name(s) for s in skills.values()))
        skill = skills[method]
    return {"choice": dict(scope, workflow=method, confirmed=True), "video_skill": skill}


def select_video(root, batch_id, ad_id, attempt_id, spec):
    plan = read_object(spec)
    if plan.get("rehearsal", False) is not False:
        raise ValueError("演练不登记正式技能选择")
    source_item = source_id(plan)
    info = verify_inputs(root, batch_id, [source_item], ident(ad_id))
    source = info["inputs"][0]
    if source["ad_id"] != ad_id or source["role"] not in {"ad", "revision_video"}:
        raise ValueError("编辑源视频与广告不一致")
    scope = dict(project_id=info["project"]["project_id"], batch_id=batch_id,
                 ad_id=ad_id, attempt_id=ident(attempt_id))
    record = Path(root) / "batches" / batch_id / "choices" / ad_id / (attempt_id + ".json")
    selection = video_selection(record, scope, plan.get("choice"))
    value = dict(selection, source_sha256=source["sha256"])
    if proof.local(selection) or proof.creative(selection):
        if source["role"] != "ad":
            raise ValueError("本地制稿使用分析原片，指定返修请走带视频的路线")
        value["analysis_video"] = source_item
    write_once(record, value)
    return value


def registered_draft(folder, ad, attempt, selection):
    path = folder / "drafts" / ad / (attempt + ".json")
    if not path.exists():
        raise ValueError("本次尚无所选技能的原稿与分镜，请先登记选择并制稿")
    link = read_object(no_symlinks(path))
    draft = read_object(no_symlinks(folder / "outputs" / (ident(link["task_id"]) + ".json"))).get("draft")
    if (not isinstance(draft, dict) or draft.get("choice") != selection["choice"]
            or draft.get("video_skill") != selection["video_skill"]):
        raise ValueError("原稿与所选技能不符")
    if draft_link(link["task_id"], draft) != link or read_object(no_symlinks(run_path(folder, draft))) != link:
        raise ValueError("制稿运行记录与分镜不符")
    return link["task_id"], draft


def run_path(folder, draft):
    return folder / "runs" / (digest(draft["run_id"].encode()) + ".json")


def draft_link(task_id, draft):
    return {"task_id": task_id, "sha256": digest(json.dumps(draft, sort_keys=True, ensure_ascii=False).encode())}


def export(root, batch_id, ad_id, attempt_id, out, spec):
    ident(ad_id)
    ident(attempt_id)
    spec = read_object(spec)
    if isinstance(spec.get("choice"), dict) and proof.creative(spec):
        raise ValueError("跨境改编和分段故事板请使用 creative_routes.py 生成分段待审包")
    rehearsal = spec.get("rehearsal", False)
    if not isinstance(rehearsal, bool):
        raise ValueError("rehearsal 必须为布尔值")
    expected = {"model", "ratio", "resolution", "seconds", "prompt", "storyboard", "mode", "max_cny", "max_usd", "title", "rehearsal", "images", "videos", "audios", "choice", "analysis_video"}
    if set(spec) - expected:
        raise ValueError("计划含未知字段")
    allowed = {"videos": {"ad", "revision_video", "motion_reference"}, "images": {"reference_image"}, "audios": {"audio"}}
    src_id = source_id(spec)
    local = "analysis_video" in spec
    selected = [src_id] if local else []
    for group in allowed:
        ids = spec.get(group, [])
        if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids) or len(ids) != len(set(ids)):
            raise ValueError(group + " 需要不重复的素材编号")
        selected.extend(ids)
    if not spec.get("images"):
        raise ValueError("换款送审需编辑源视频和产品参考图")
    info = verify_inputs(root, batch_id, selected, ad_id)
    batch_dir = Path(root) / "batches" / batch_id
    scope = dict(project_id=info["project"]["project_id"], batch_id=batch_id,
                 ad_id=ad_id, attempt_id=attempt_id)
    record = None if rehearsal else batch_dir / "choices" / ad_id / (attempt_id + ".json")
    selection = {}
    if not rehearsal or "choice" in spec:
        selection = video_selection(record, scope, spec.pop("choice", None))
    records = {r["item_id"]: r for r in info["inputs"]}
    for group, roles in allowed.items():
        if any(records[item]["role"] not in roles for item in spec.get(group, [])):
            raise ValueError("素材用途不匹配")
    videos = spec.get("videos", [])
    source_role = "revision_video" if info["batch"]["kind"] == "revision" else "ad"
    if records[src_id]["role"] != source_role or any(records[i]["role"] != "motion_reference" for i in videos[1:]):
        raise ValueError("须先列本广告编辑源视频，之后只能列动作参考视频")
    workflow = batch_dir / "workflow.json"
    milestone = batch_dir / "workflow-complete.json"
    config = read_json(no_symlinks(workflow)) if workflow.exists() else None
    if config is None and milestone.exists():
        raise ValueError("已完成的换款图片缺少计划")
    if info["batch"]["kind"] != "revision":
        has_page = config["pages"] if config is not None else any(
            r.get("role") == "landing" and r.get("ad_id") in (None, ad_id)
            for _, r in metadata(batch_dir / "records"))
        if not has_page:
            raise ValueError("批次缺少原始资料：landing")
    task_id, draft = None, None
    if not rehearsal:
        if not record.is_file() or config is None:
            raise ValueError("本次技能选择尚未登记或分镜缺少生产计划")
        task_id, draft = registered_draft(batch_dir, ad_id, attempt_id, selection)
        chosen = dict(selection, source_sha256=records[src_id]["sha256"])
        if local:
            chosen["analysis_video"] = src_id
            if draft.get("analysis_video") != src_id or source_role != "ad":
                raise ValueError("分析原片与制稿记录不符")
        if read_object(no_symlinks(record)) != chosen:
            raise ValueError("选择时的原片不符")
        if any(spec.get(group, []) != draft[group] for group in allowed) or spec.get("prompt") != draft["prompt"]:
            raise ValueError("素材顺序或提示词偏离本次原稿，请重新制稿")
    shots = export_tasks(root, batch_id, ad_id, spec, records, config, src_id, task_id)
    if config is not None:
        required = [item["id"] for item in config["views"] + config["pages"]]
        if milestone.exists():
            if read_json(no_symlinks(milestone))["tasks"] != required:
                raise ValueError("整套换款图片与当前计划不一致")
        elif any(task_status(root, batch_id, i)["status"] != "completed" for i in required):
            raise ValueError("整套换款图片尚未完成")
        if len(shots) != 1 or not shots[0]["path"].endswith(".json"):
            raise ValueError("请为当前广告指定唯一的逐帧分镜表")
        timeline = read_json(shots[0]["path"])
        if draft and (timeline.get("draft") != draft or draft["shots"] != timeline.get("shots")):
            raise ValueError("实际分镜与制稿记录不一致")
        from timeline import build_shots, model_shots
        clock = Path(shots[0]["path"]).with_name(shots[0]["task"]["task_id"] + "-frames.json")
        if digest(no_symlinks(clock).read_bytes()) != timeline["clock_sha256"]:
            raise ValueError("原片时间线发生变化")
        info_clock = read_json(clock)
        shots_text = build_shots(info_clock, timeline["shots"])
        if shots_text != timeline["storyboard"] or timeline["source"] != info_clock["source"]:
            raise ValueError("分镜与原片时间线不一致")
        spec["notes"] = "\n\n".join(shots_text)
        if spec.get("seconds", 0) < info_clock["seconds"]:
            raise ValueError("模型时长短于完整原片")
        if records[src_id]["sha256"] != timeline["source"]:
            raise ValueError("编辑源视频与分镜不一致")
        image_ids = spec["images"]
        if not set(image_ids).issubset({v["id"] for v in config["views"]}):
            raise ValueError("引用了未列入制图计划的图片")
        edit = spec.get("mode") == "edit"
        if edit and (len(spec["videos"]) != 1 or spec.get("audios") or spec["seconds"] != info_clock["seconds"]):
            raise ValueError("当前视频编辑仅用一条源视频及片内音轨，时长须与原片向上取整一致")
        views = [v for v in config["views"] if v["id"] in image_ids]
        if local:
            from local_replica import verify_audio
            views = proof.local_board(json.loads(draft["original"]), info_clock["cut_candidates"])
            verify_audio(batch_dir, records[src_id], records[draft["audios"][0]], spec["seconds"])
        spec["prompt"] = proof.model_prompt(spec.get("prompt"), views, image_ids, edit)
        instructions = proof.model_shots(info_clock, timeline["shots"], image_ids, edit)
        if spec.get("storyboard") and spec["storyboard"] != instructions:
            raise ValueError("提示词与已登记分镜不一致")
        spec["storyboard"] = instructions
        if len({records[item]["sha256"] for item in image_ids}) != len(image_ids):
            raise ValueError("送审参考图重复")
    manifest = {"schema": 1, "project": info["project"], "batch": info["batch"], "inputs": info["inputs"], **selection}
    if selection:
        spec["notes"] = (proof.heading(selection) + "\n\n" + spec.get("notes", "")).strip()
    if draft:
        expected_sources = {g: [{k: records[x][k] for k in ("sha256","role","source")}
                                 for x in spec.get(g, [])] for g in allowed}
        proof.check_draft(draft, selection, expected_sources)
        parts = [spec["prompt"].strip()] + [x.strip() for x in spec["storyboard"]]
        boundaries = [0] + [row["end_frame"] for row in draft["shots"]]
        manifest["timing"] = {"frames": info_clock["frames"],
                              "timestamps": {str(n): info_clock["timestamps"][n] for n in boundaries}}
        manifest["views"] = [{"id": v["id"], "description": v["description"]} for v in views]
        if local:
            manifest["timing"]["cut_candidates"] = info_clock["cut_candidates"]
        manifest.update(draft=draft, draft_binding=proof.binding(draft, expected_sources, spec["notes"], parts))
        if len(json.dumps(manifest, ensure_ascii=False, indent=2).encode()) >= 1000000:
            raise ValueError("提交清单含原稿超过画布上限，不能截断原稿送审")
    return write_package(batch_dir, out, scope, manifest, spec)


def write_package(batch_dir, out, scope, manifest, spec):
    """共用待审收件格式，不上传、不提交。"""
    out = Path(out)
    allowed = proof.MEDIA
    srcs, groups, roles = {}, {}, {}
    records = {r["item_id"]: r for r in manifest["inputs"]}
    manifest_path = out / "manifest.json"
    if "draft" in manifest:
        if manifest_path.exists() and read_object(no_symlinks(manifest_path)) != manifest:
            raise ValueError("输出目录已用于其他送审版本")
    write_once(manifest_path, manifest)
    for group in allowed:
        ids = spec.get(group, [])
        srcs[group], groups[group], roles[group] = [], [], []
        for item in ids:
            rec = records[item]
            source = no_symlinks(batch_dir / rec["path"])
            data = source.read_bytes()
            if digest(data) != rec["sha256"]:
                raise ValueError("素材校验失败")
            dest = out / ("asset-" + item + source.suffix)
            save_bytes(dest, data)
            groups[group].append(dest.name)
            roles[group].append(rec["role"])
            srcs[group].append({"sha256": rec["sha256"], "role": rec["role"], "source": rec["source"]})
    plan = {k: v for k, v in spec.items() if k not in allowed and k != "analysis_video"}
    plan.update(groups)
    plan.update({"project": manifest["project"]["canvas_project"],
                 "version": "-".join(scope[k] for k in ("batch_id", "ad_id", "attempt_id")),
                 "roles": roles,
                 "replacement": {**scope,
                                 "manifest_sha256": digest(manifest_path.read_bytes()),
                                 "manifest": base64.b64encode(manifest_path.read_bytes()).decode("ascii"),
                                 "sources": srcs}})
    write_once(out / "request.json", plan)
    return {"plan": str(out / "request.json"), "manifest": str(manifest_path), "replacement": plan["replacement"],
            "warning": "尚需核对图片款式、必要视角和操作系统级隔离"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("skills", help="查看第三步可选技能及原始来源")
    p = sub.add_parser("init")
    p.add_argument("root"); p.add_argument("--name", required=True); p.add_argument("--variant", required=True)
    p = sub.add_parser("batch")
    p.add_argument("root"); p.add_argument("batch_id"); p.add_argument("--kind", choices=sorted(KINDS), required=True)
    p = sub.add_parser("import")
    p.add_argument("root"); p.add_argument("batch_id"); p.add_argument("item_id")
    p.add_argument("--role", choices=sorted(ROLES), required=True); p.add_argument("--source", required=True); p.add_argument("--ad-id")
    p = sub.add_parser("verify")
    p.add_argument("root"); p.add_argument("batch_id")
    p = sub.add_parser("select")
    p.add_argument("root"); p.add_argument("batch_id"); p.add_argument("--ad-id", required=True)
    p.add_argument("--attempt-id", required=True); p.add_argument("--spec", required=True)
    p = sub.add_parser("export")
    p.add_argument("root"); p.add_argument("batch_id"); p.add_argument("--ad-id", required=True); p.add_argument("--attempt-id", required=True)
    p.add_argument("--out", required=True); p.add_argument("--spec", required=True)
    p = sub.add_parser("task")
    p.add_argument("root"); p.add_argument("batch_id"); p.add_argument("task_id")
    p.add_argument("--kind", choices=sorted(TASK_KINDS), required=True)
    p.add_argument("--depends", action="append", required=True); p.add_argument("--description", required=True); p.add_argument("--ad-id")
    p = sub.add_parser("task-status")
    p.add_argument("root"); p.add_argument("batch_id"); p.add_argument("task_id")
    p = sub.add_parser("complete")
    p.add_argument("root"); p.add_argument("batch_id"); p.add_argument("task_id"); p.add_argument("--source", required=True)
    args = parser.parse_args()
    try:
        if args.command == "skills":
            result = read_object(no_symlinks(VIDEO_SKILLS))
        elif args.command == "init":
            result = create_project(args.root, args.name, args.variant)
        elif args.command == "batch":
            result = create_batch(args.root, args.batch_id, args.kind)
        elif args.command == "import":
            result = import_file(args.root, args.batch_id, args.item_id, args.role, args.source, args.ad_id)
        elif args.command == "verify":
            result = verify(args.root, args.batch_id)
        elif args.command == "select":
            result = select_video(args.root, args.batch_id, args.ad_id, args.attempt_id, args.spec)
        elif args.command == "export":
            result = export(args.root, args.batch_id, args.ad_id, args.attempt_id, args.out, args.spec)
        elif args.command == "task":
            result = define_task(args.root, args.batch_id, args.task_id, args.kind, args.depends, args.description, args.ad_id)
        elif args.command == "task-status":
            result = task_status(args.root, args.batch_id, args.task_id)
        else:
            result = complete_task(args.root, args.batch_id, args.task_id, args.source)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, json.JSONDecodeError, subprocess.SubprocessError, UnicodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
