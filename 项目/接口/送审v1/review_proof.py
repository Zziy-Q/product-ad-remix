import base64
import hashlib
import json
import re
from pathlib import Path

CATALOG = Path(__file__).resolve().with_name("video_skills.json")
SCOPE = ("project_id", "batch_id", "ad_id", "attempt_id")
MEDIA = ("videos", "images", "audios")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def distinct(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, "重复字段：" + name)
        result[name] = value
    return result


def decode(replacement):
    try:
        raw = base64.b64decode(replacement["manifest"], validate=True)
        require(len(raw) <= 1000000 and hashlib.sha256(raw).hexdigest() == replacement["manifest_sha256"],
                "生产清单内容不符")
        data = json.loads(raw, object_pairs_hook=distinct)
        require(isinstance(data, dict), "生产清单必须是对象")
        return data
    except (TypeError, KeyError, RecursionError) as exc:
        raise ValueError("生产清单格式错误") from exc


def filled(value):
    return isinstance(value, str) and value.strip() and "\0" not in value


def snapshot(entry, catalog=False):
    fields = ("label", "source", "version")
    if isinstance(entry, dict) and ("original_name" in entry or "package_name" in entry):
        fields += ("original_name", "package_name")
    required = fields + ("recommend_when",) if catalog else fields
    require(isinstance(entry, dict) and all(filled(entry.get(k)) for k in required), "视频分析技能资料不完整")
    return {k: entry[k] for k in fields}


def chosen(scope, choice):
    require(isinstance(choice, dict) and choice.get("confirmed") is True,
            "请先逐条推荐视频分析技能，等用户明确选择")
    method = choice.get("workflow")
    require(isinstance(method, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", method)
            and choice == {**scope, "workflow": method, "confirmed": True},
            "请为本项目、本批次、本广告和本次尝试明确选择一项视频分析技能")
    return method


def display_name(skill):
    return (skill["original_name"] + " · " if "original_name" in skill else "") + skill["label"]


def heading(selection):
    # 旧版画布逐字核对标题。市场原名和包名保存在技能快照里。
    choice = selection["choice"]
    return (f"广告 {choice['ad_id']} · 尝试 {choice['attempt_id']} · {selection['video_skill']['label']}\n"
            "仅确认视频分析技能，生成须另行确认。")


LOCAL = "local-replica"


def local(selection):
    return selection.get("choice", {}).get("workflow") == LOCAL


def local_views(original):
    labels = original["labels"]
    images = original["images"]
    require(isinstance(labels, dict) and isinstance(images, list) and 1 <= len(images) <= 10
            and all(filled(x) for x in images) and len(set(images)) == len(images)
            and set(images) == set(labels), "本地稿的视角与图片清单必须一一对应")
    require(all(isinstance(tags, list) and tags and all(filled(x) for x in tags)
                for tags in labels.values()), "图片缺少已核对的视角或结构标签")
    return [{"id": ref, "description": "、".join(labels[ref])} for ref in images]


def local_board(original, cuts):
    require(isinstance(original, dict) and set(original) - {"ignored_cuts"} ==
            {"images", "labels", "prompt", "shots"}, "本地原稿字段不符")
    views = local_views(original)
    shots = original["shots"]
    require(isinstance(shots, list) and shots and all(isinstance(s, dict) for s in shots),
            "缺少本地分镜")
    ignored = original.get("ignored_cuts", {})
    missing = set(cuts) - {s.get("end_frame") for s in shots}
    require(isinstance(ignored, dict) and set(ignored) == {str(n) for n in missing}
            and all(filled(x) for x in ignored.values()), "未核对的候选切点需补镜或逐项写明理由")
    previous = None
    seen = set()
    for i, shot in enumerate(shots, 1):
        refs = [x.strip() for x in shot["素材"].split(",")]
        if refs == ["无"] and shot["替换"] == "无":
            continue
        title = f"第{i}镜"
        require(len(set(refs)) == len(refs) and set(refs) <= set(original["images"]),
                title + "引用了重复或未知的商品图")
        require(type(shot.get("连续")) is bool and filled(shot.get("开始")) and filled(shot.get("结束")),
                title + "缺少起止状态或衔接判断")
        if previous is not None and shot["连续"]:
            require(shot["开始"] == previous, title + "与前一镜的商品状态不连续")
        previous = shot["结束"]
        needs = shot.get("needs")
        require(isinstance(needs, list) and needs, title + "缺少所需视角和结构")
        for tags in needs:
            require(isinstance(tags, list) and tags and all(filled(x) for x in tags)
                    and any(set(tags) <= set(original["labels"][ref]) for ref in refs),
                    title + "所需特征缺少同一张引用图的依据")
        for key in ("开始", "结束"):
            state = shot.get(key + "结构", shot[key])
            require(any(state in tags for tags in needs), title + "缺少" + key + "结构的图片依据")
        seen.update(refs)
    require(seen == set(original["images"]), "送审清单有未使用的图片")
    text = [original["prompt"], *(s["逐镜提示词"] for s in shots),
            *(view["description"] for view in views)]
    require(all(filled(t) and not re.search(r"(?:视频|@video)\s*\d", t, re.I) for t in text),
            "本地制稿不传视频，模型提示词不得引用视频附件")
    return views


def check_draft(draft, selection, sources):
    require(isinstance(draft, dict), "缺少所选技能的制稿记录，请重新制稿")
    require(draft.get("choice") == selection["choice"] and draft["choice"].get("confirmed") is True
            and draft.get("video_skill") == selection["video_skill"], "制稿记录与技能选择不符")
    require(filled(draft.get("run_id")) and len(draft["run_id"]) <= 200
            and filled(draft.get("original")) and filled(draft.get("prompt")), "缺少运行编号、技能原稿或总提示词")
    require(draft["run_id"].strip() == draft["run_id"] and draft["run_id"].isprintable(),
            "运行编号不能含首尾空格或控制字符")
    require(hashlib.sha256(draft["original"].encode()).hexdigest() == draft.get("original_sha256"),
            "技能原稿与本次制稿记录的校验值不符")
    require(isinstance(draft.get("shots"), list) and draft["shots"]
            and all(isinstance(item, dict) and filled(item.get("逐镜提示词")) for item in draft["shots"]),
            "制稿记录缺少逐镜提示词")
    if local(selection):
        require(sources["videos"] == [] and sources["images"] and len(sources["audios"]) == 1
                and filled(draft.get("analysis_video")) and filled(draft.get("source_sha256"))
                and draft.get("audio_sha256") == sources["audios"][0]["sha256"],
                "本地制稿只传商品图和分析原片的独立音频")
        raw = json.loads(draft["original"], object_pairs_hook=distinct)
        require(isinstance(raw, dict) and all(raw.get(k) == draft[k] for k in ("images", "prompt", "shots")),
                "本地原稿与分镜、提示词或图片顺序不符")
    else:
        require(sources["videos"] and sources["images"] and
                draft.get("source_sha256") == sources["videos"][0]["sha256"], "制稿记录与编辑源视频不符")
    for group in MEDIA:
        ids = draft.get(group)
        require(isinstance(ids, list) and len(ids) == len(sources[group])
                and all(filled(x) for x in ids) and len(set(ids)) == len(ids), "制稿素材编号或数量不符")


def binding(draft, sources, notes, parts):
    raw = json.dumps([draft, sources, notes, parts], ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def model_prompt(text, views, image_ids, edit=False):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("缺少总提示词")
    if re.search(r"(?:图|@image)\s*\d", text, re.I):
        raise ValueError("总提示词中的产品图号由程序按上传顺序生成")
    if edit:
        text = re.sub(r"视频\s*1(?!\d)", "@video1", text)
        if not re.search(r"@video1(?![a-zA-Z_0-9])", text) or re.search(r"视频\s*\d", text):
            raise ValueError("视频编辑需在总提示词中指明唯一编辑源视频1")
    descriptions = {v["id"]: v["description"].strip() for v in views if v["id"] in image_ids}
    label = "@image" if edit else "图"
    legend = "；".join(f"{label}{n}为{descriptions[item]}" for n, item in enumerate(image_ids, 1))
    return text.strip() + "\n" + legend + "。"


def build_shots(timeline, shots):
    start = 0
    lines = []
    for shot in shots:
        stop = shot["end_frame"]
        if type(stop) is not int or not start < stop <= timeline["frames"]:
            raise ValueError("镜头结束帧越界或顺序错误")
        fields = ("画面", "运镜", "动作", "保留", "替换", "画面文字", "字幕", "口播", "中文", "环境音", "素材")
        if any(not isinstance(shot.get(k), str) or not shot[k].strip() for k in fields):
            raise ValueError("逐镜内容缺项，原片无对应内容时写明无")
        instruction = shot.get("逐镜提示词")
        if not isinstance(instruction, str) or instruction.strip() in ("", "无"):
            raise ValueError("缺少逐镜提示词，请描述目标画面")
        if re.search(r"\[\d+,\d+\)|(?:画面|口播|中文|字幕|环境音|素材)　|(?:图|@image)\s*\d", instruction, re.I):
            raise ValueError("逐镜提示词只写目标画面，时间码和图号由程序生成")
        if shot["素材"].strip() == "无" and shot["替换"].strip() != "无":
            raise ValueError("替换镜头需指定参考图")
        times = timeline["timestamps"]
        lines.append(f'[{start},{stop}) {times[start]}–{times[stop]} 秒\n' +
                     "\n".join(f"{k}　{shot[k]}" for k in fields) +
                     "\n逐镜提示词　" + instruction.strip())
        start = stop
    if start != timeline["frames"]:
        raise ValueError("分镜没有覆盖末帧")
    return lines


def model_shots(timeline, shots, image_ids, edit=False):
    label = "@image" if edit else "图"
    numbers = {item: f"{label}{index}" for index, item in enumerate(image_ids, 1)}
    start = 0
    result = []
    for shot in shots:
        stop = shot["end_frame"]
        times = timeline["timestamps"]
        interval = f"{float(times[start]):.2f}–{float(times[stop]):.2f}秒"
        refs = [item.strip() for item in shot["素材"].split(",")]
        if refs != ["无"]:
            if any(item not in numbers for item in refs):
                raise ValueError("分镜引用的参考图未列入送审计划")
            interval += "（参考" + "、".join(numbers[item] for item in refs) + "）"
        result.append(interval + "，" + shot["逐镜提示词"].strip())
        start = stop
    return result


def stored_draft(manifest, replacement, notes, parts, mode):
    draft = manifest.get("draft")
    sources = replacement["sources"]
    check_draft(draft, manifest, sources)
    inputs = {r["item_id"]: r for r in manifest["inputs"]}
    for group in MEDIA:
        for item, src in zip(draft[group], sources[group]):
            require(all(inputs[item][k] == src[k] for k in ("role", "sha256", "source")),
                    "制稿记录中的素材与实际送审顺序不符")
    timing = manifest["timing"]
    if local(manifest):
        source = inputs[draft["analysis_video"]]
        ad = manifest["choice"]["ad_id"]
        require(mode == "reference" and source["role"] == "ad" and source["ad_id"] == ad
                and source["sha256"] == draft["source_sha256"]
                and inputs[draft["audios"][0]]["ad_id"] == ad
                and sources["audios"][0]["role"] == "audio"
                and all(s["role"] == "reference_image" for s in sources["images"]),
                "分析原片、音轨、素材用途或模式不符")
        raw = json.loads(draft["original"])
        require(manifest["views"] == local_board(raw, timing["cut_candidates"]), "本地图片说明不符")
    clock = {"frames": timing["frames"], "timestamps": {int(n): t for n, t in timing["timestamps"].items()}}
    require(notes == heading(manifest) + "\n\n" + "\n\n".join(build_shots(clock, draft["shots"])),
            "原片分镜与核对说明不符")
    edit = mode == "edit"
    main = model_prompt(draft["prompt"], manifest["views"], draft["images"], edit)
    require(parts == [main] + model_shots(clock, draft["shots"], draft["images"], edit),
            "总提示词或逐镜内容与制稿记录不符")
    require(manifest.get("draft_binding") == binding(draft, sources, notes, parts),
            "原稿、素材或最终请求已变化，请重新送审")
    return dict(snapshot(manifest["video_skill"]), run_id=draft["run_id"], original=draft["original"],
                sha256=draft["original_sha256"])


def check_catalog(manifest):
    method = manifest["choice"]["workflow"]
    try:
        catalog = json.loads(CATALOG.read_bytes(), object_pairs_hook=distinct)
    except OSError as exc:
        raise ValueError("视频分析技能目录不可读") from exc
    require(isinstance(catalog, dict) and method in catalog, "未登记的视频分析技能")
    skill = snapshot(catalog[method], catalog=True)
    if method == "chatcut-ugc" and "original_name" not in manifest.get("video_skill", {}):
        skill = {k: skill[k] for k in ("label", "source", "version")}
    require(manifest.get("video_skill") == skill, "技能、来源或版本不匹配，请重新核对")


def validate(manifest, replacement, notes, parts, mode, *, verify_catalog=True):
    try:
        scope = {k: replacement[k] for k in SCOPE}
        require(all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", x)
                    for x in scope.values()), "送审身份不符")
        chosen(scope, manifest.get("choice"))
        if verify_catalog:
            check_catalog(manifest)
        return stored_draft(manifest, replacement, notes, parts, mode)
    except (KeyError, TypeError, AttributeError, IndexError, OSError, OverflowError, RecursionError) as exc:
        raise ValueError("无法复核技能选择和原稿，请重新送审") from exc
