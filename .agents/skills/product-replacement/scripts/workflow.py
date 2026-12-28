#!/usr/bin/env python3
"""按生产清单分派制图任务，登记真实产物并输出页面预览。"""
import argparse
import html
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import quote

import production as p


def directory(root, batch):
    return Path(root).resolve() / "batches" / p.ident(batch)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def product_evidence(config, records):
    """每一张供货图都要有用途。仅将标明用于制图的证据交给图像工具。"""
    products = {k for k, value in records.items() if value["role"] == "product"}
    rows = config.get("evidence")
    require(isinstance(rows, list) and all(isinstance(r, dict) for r in rows),
            "供货资料须逐张登记 evidence，单图也须标明结构、颜色、部件或排除理由")
    ids = [r.get("id") for r in rows]
    require(len(ids) == len(set(ids)) and set(ids) == products, "供货资料未逐张核对或编号重复")
    for row in rows:
        require(row.get("use") in {"structure", "color", "detail", "exclude"}
                and isinstance(row.get("note"), str) and row["note"].strip(),
                "逐张说明实物依据及适用边界")
    require(any(r["use"] == "structure" for r in rows), "请选择能看清整机结构的实物依据")
    return [r for r in rows if r["use"] != "exclude"]


def image_inputs(root, batch):
    folder = directory(root, batch)
    items = [name for name, row in p.metadata(folder / "records")
             if row.get("role") in ("product", "landing") and not row.get("ad_id")]
    return p.verify_inputs(root, batch, items)


def plan(root, batch, config):
    info = image_inputs(root, batch)
    records = {r["item_id"]: r for r in info["inputs"]}
    evidence = product_evidence(config, records)
    views, pages = config["views"], config["pages"]
    require(isinstance(views, list) and views and isinstance(pages, list), "需配置主图和页面位置列表")
    require(isinstance(config.get("copy", ""), str), "页面文案应为文字")
    require(isinstance(config.get("facts", ""), str), "商品事实应为文字")
    ids = [p.ident(row["id"]) for row in views + pages]
    require(len(set(ids)) == len(ids), "任务编号重复")
    view_ids = [v["id"] for v in views]
    folder = directory(root, batch)
    for row in views:
        require(records[row["product"]]["role"] == "product", "视角需引用商品实物资料")
        require(any(r["id"] == row["product"] and r["use"] == "structure" for r in evidence),
                "视角的主参考必须是结构图，色卡和局部图仅作补充")
        require(row["description"].strip(), "请写明视角和使用状态")
        name = row["id"]
        record = folder / "records" / (name + ".json")
        if record.exists():
            prior = p.read_json(p.no_symlinks(record))
            require(prior["role"] == "reference_image" and not prior["ad_id"], "视角编号与素材冲突")
    for row in pages:
        require(records[row["landing"]]["role"] == "landing", "页面需引用原站图片")
        require(isinstance(row["views"], list) and row["views"] and set(row["views"]) <= set(view_ids)
                and len(set(row["views"])) == len(row["views"]), "页面参考图缺失、重复或未知")
    require({r["item_id"] for r in info["inputs"] if r["role"] == "landing"} ==
            {row["landing"] for row in pages}, "页面位置未覆盖全部原站图片")
    p.write_once(folder / "workflow.json", config)
    define_images(root, batch, config, evidence)
    return next_task(root, batch)


def define_images(root, batch, config, evidence):
    for i, row in enumerate(config["views"]):
        deps = ["input:" + r["id"] for r in evidence]
        if i:
            deps.append("task:" + config["views"][0]["id"])
        p.define_task(root, batch, row["id"], "product_view", deps, row["description"])
    for row in config["pages"]:
        deps = ["input:" + row["landing"]] + ["task:" + name for name in row["views"]]
        p.define_task(root, batch, row["id"], "page_image", deps, row.get("description") or row["id"])


def next_task(root, batch):
    folder = directory(root, batch)
    config = p.read_json(folder / "workflow.json")
    info = image_inputs(root, batch)
    records = {r["item_id"]: r for r in info["inputs"]}
    evidence = product_evidence(config, records)
    subject = info["project"]["variant"] + "。" + config.get("facts", "")
    views = config["views"]
    if any(not (folder / "tasks" / (p.ident(row["id"]) + ".json")).exists()
           for row in views + config["pages"]):
        define_images(root, batch, config, evidence)
    completed = {}
    view_hashes = set()
    for row in views + config["pages"]:
        name = row["id"]
        state = p.task_status(root, batch, name)
        is_view = row in views
        if state["status"] == "completed":
            completed[name] = state["path"]
            if is_view:
                require(state["sha256"] not in view_hashes, "同一图片不能充当多个视角")
                view_hashes.add(state["sha256"])
                p.import_file(root, batch, name, "reference_image", state["path"])
            continue
        require(state["status"] == "pending", f"{name} 受阻或失效，请核对依赖和产物")
        if is_view:
            selected = sorted(evidence, key=lambda r: r["id"] != row["product"])
            ids = [r["id"] for r in selected]
            images = [str(folder / records[item]["path"]) for item in ids]
            prompt = f"制作一张白底商品图。目标变体为{subject}。视角和状态为{row['description']}。图1是整机结构依据。保持结构、材质、比例及标识一致，白底柔光，完整展示商品。"
            for index, ref in enumerate(selected, 1):
                prompt += f"图{index}仅用于{ref['note']}。"
            if completed:
                images.append(completed[views[0]["id"]])
                prompt += f"图{len(images)}为本批主图，保持同款外观，按指定视角改变机位或使用状态。"
        else:
            images = [str(folder / records[row["landing"]]["path"])] + [completed[x] for x in row["views"]]
            prompt = f"编辑图1，按后续产品多视角参考图将图中所有旧商品替换为{subject}。保持原图的画幅、构图、视角、场景、道具、人物、排版和全部文字。匹配原图光影与透视。{row.get('description', '')}"
        return {"task": name, "status": "pending", "tool": "image_gen__imagegen",
                "referenced_image_paths": images, "prompt": prompt}
    p.write_once(folder / "workflow-complete.json", {"tasks": list(completed)})
    return {"status": "complete", "outputs": completed}


def receive(root, batch, name, source):
    folder = directory(root, batch)
    source = p.no_symlinks(source)
    require(source.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}, "请提供实际图片文件")
    state = p.task_status(root, batch, name)
    if state["status"] != "completed":
        require(next_task(root, batch).get("task") == name, "请按当前任务顺序收件")
    output = folder / "outputs" / (name + source.suffix.lower())
    output.parent.mkdir(exist_ok=True)
    require(not output.parent.is_symlink(), "产物目录不能是软链")
    content = source.read_bytes()
    if not output.exists():
        if state["task"]["kind"] == "product_view":
            for view in p.read_json(folder / "workflow.json")["views"]:
                if view["id"] == name:
                    break
                prior = p.task_status(root, batch, view["id"])
                require(prior["sha256"] != p.digest(content), "同一图片不能充当多个视角")
        with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
            staged = Path(tmp) / output.name
            staged.write_bytes(content)
            verified = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(staged),
                                       "-f", "null", "-"], capture_output=True, timeout=90)
            require(verified.returncode == 0, "图片无法完整解码，请重新收件")
            try:
                os.link(staged, output)
            except FileExistsError:
                pass
    require(p.no_symlinks(output).read_bytes() == content, "已有不同产物，请保留原件并另建批次")
    p.complete_task(root, batch, name, output)
    return next_task(root, batch)


def preview(root, batch):
    folder = directory(root, batch)
    config = p.read_json(folder / "workflow.json")
    require(config["pages"], "本批没有页面任务")
    result = next_task(root, batch)
    require(result["status"] == "complete", "整套换款图片完成后才能整理差异")
    records = {r["item_id"]: r for r in image_inputs(root, batch)["inputs"]}
    rows, differences = [], []
    for index, page in enumerate(config["pages"], 1):
        name = page["id"]
        origin = records[page["landing"]]
        output = Path(result["outputs"][name]).relative_to(folder).as_posix()
        rows.append(f'<figure><img src="{quote(output)}" alt="{html.escape(name)}"></figure>')
        differences.append({"position": index, "id": name, "original": origin["path"],
                            "edited": output, "evidence": page["views"], "issue": "",
                            "suggestion": "", "decision": "待核对"})
    document = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>换款页面预览</title><style>body{margin:auto;max-width:900px}'
                'img{width:100%;display:block}figure{margin:0}p{white-space:pre-wrap}</style>'
                + "".join(rows) + "<p>" + html.escape(config.get("copy", "")) + "</p></html>")
    path = folder / "preview.html"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(document, encoding="utf-8")
        os.replace(staged, path)
    log = folder / "differences.json"
    if not log.exists():
        p.write_once(log, differences)
    return {"preview": str(path), "differences": str(log)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "next", "receive", "preview"])
    parser.add_argument("root")
    parser.add_argument("batch")
    parser.add_argument("args", nargs="*")
    args = parser.parse_args()
    functions = {"plan": plan, "next": next_task, "receive": receive, "preview": preview}
    try:
        if args.action == "plan":
            args.args = [p.read_json(args.args[0])]
        result = functions[args.action](args.root, args.batch, *args.args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (IndexError, TypeError, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
