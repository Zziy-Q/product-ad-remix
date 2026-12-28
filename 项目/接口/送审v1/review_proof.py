import base64
import hashlib
import json
import math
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


COPY = "shop-video-remake"
BOARD = "seedance-storyboard-replication"


def creative(selection):
    return selection.get("choice", {}).get("workflow") in (COPY, BOARD)


def part_attempt(parent, index, count):
    name = parent if count == 1 else f"{parent}-part{index:02d}"
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name), "请缩短制作尝试号，预留分段后缀")
    return name


def approved_script(raw, method, clock):
    """从本次确认的整片原稿重建各段，制稿与画布共用此处的切点、图序和台词规则。"""
    common = {
        "workflow",
        "source_sha256",
        "run_id",
        "script_confirmed",
        "images_confirmed",
        "assets",
        "segments",
        "shots",
    }
    copy = method == COPY
    if copy:
        common |= {"market", "language", "subtitle_language"}
    require(
        isinstance(raw, dict)
        and common <= set(raw) <= common | {"ignored_cuts", "price_evidence"}
        and raw["workflow"] == method
        and method in (COPY, BOARD),
        "技能原稿与本次选择不符",
    )
    require(raw["script_confirmed"] is True and raw["images_confirmed"] is True, "请先确认脚本与本次制稿图")
    require(
        filled(raw["run_id"])
        and 0 < len(raw["run_id"]) <= 180
        and raw["run_id"].isprintable()
        and raw["run_id"].strip() == raw["run_id"],
        "本次制稿运行编号无效",
    )
    assets, segments, shots = raw["assets"], raw["segments"], raw["shots"]
    require(
        isinstance(assets, dict)
        and assets
        and isinstance(segments, list)
        and segments
        and isinstance(shots, list)
        and shots
        and all(isinstance(s, dict) for s in shots + segments),
        "缺少本次已审图片、分段或逐镜稿",
    )
    for key, asset in assets.items():
        require(
            re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key)
            and isinstance(asset, dict)
            and set(asset) == {"kind", "description", "sha256"}
            and filled(asset["description"])
            and re.fullmatch("[a-f0-9]{64}", asset["sha256"]),
            "图片必须有编号、类型、用途和原件校验值",
        )
    require(len({v["sha256"] for v in assets.values()}) == len(assets), "请复用原图编号，勿重复登记同图")
    require(all(type(s.get("end_frame")) is int for s in shots), "逐镜截止帧须为整数")
    notes = build_shots(clock, shots)
    boundaries = [0] + [s["end_frame"] for s in shots]
    ignored = raw.get("ignored_cuts", {})
    require(
        isinstance(ignored, dict)
        and set(ignored) == {str(i) for i in set(clock["cut_candidates"]) - set(boundaries)}
        and all(filled(x) for x in ignored.values()),
        "请逐项核对未采用的候选切点",
    )
    times = clock["timestamps"]
    total = float(times[clock["frames"]])
    require(
        0 < total and all(float(times[b]) > float(times[a]) for a, b in zip(boundaries, boundaries[1:])),
        "原片时间线异常",
    )
    if copy:
        require(all(filled(raw[k]) for k in ("market", "language", "subtitle_language")), "请指明市场和口播、字幕语言")
        for i, shot in enumerate(shots):
            require(
                all(filled(shot.get(k)) for k in ("target_voice", "target_subtitle", "reason")),
                "逐镜填写目标口播、目标字幕与改编理由，空项写无",
            )
            notes[i] += (
                f"\n目标口播　{shot['target_voice']}\n目标字幕　{shot['target_subtitle']}"
                f"\n改编理由　{shot['reason']}"
            )
    else:
        require(
            total <= 30 and len(segments) == (1 if total <= 17 else 2),
            "故事板仅支持 30 秒以内的原片，超过 17 秒需按叙事切点分两段",
        )
    start, used, boards, results = 0, set(), set(), []
    for i, seg in enumerate(segments, 1):
        require(
            {"end_frame", "images", "seconds", "prompt"}
            <= set(seg)
            <= {"end_frame", "images", "seconds", "prompt", "join"},
            "分段字段不符",
        )
        stop, ids, seconds = seg["end_frame"], seg["images"], seg["seconds"]
        require(type(stop) is int and stop in boundaries[start + 1 :], "每段必须按顺序结束在已核对的镜头边界")
        end = boundaries.index(stop)
        offset = float(times[boundaries[start]])
        duration = float(times[stop]) - offset
        require(
            type(seconds) is int and 4 <= seconds <= 30 and filled(seg["prompt"]), "每段需提示词与 4 至 30 秒整数时长"
        )
        require(
            isinstance(ids, list)
            and 1 <= len(ids) <= (10 if copy else 4)
            and all(filled(x) and x in assets for x in ids)
            and len(set(ids)) == len(ids),
            "分段图片数量或编号不符",
        )
        require(i == 1 or filled(seg.get("join")), "请写明与上一段的动作、机位和声音衔接")
        kinds = [assets[k]["kind"] for k in ids]
        if copy:
            require(kinds[0] == "shot" and set(kinds) <= {"shot", "product", "person"}, "跨境改编首图须为独立分镜竖图")
            require(seconds >= math.ceil(duration - 1e-6), "时长不足，请在动作边界重新分段")
            lead = f"目标市场 {raw['market']}。口播语言 {raw['language']}。字幕语言 {raw['subtitle_language']}。"
        else:
            require(
                kinds[0] == "board"
                and ids[0] not in boards
                and set(kinds[1:]) <= {"person", "product"}
                and kinds.count("person") <= 1
                and kinds.count("product") <= 2,
                "首图只用本段故事板，最多一张人物图和两张商品图",
            )
            boards.add(ids[0])
            if len(segments) == 2:
                require(5 <= duration <= 15, "请按叙事边界分成两个各 5 到 15 秒的片段")
            require(min(15, math.ceil(duration - 1e-6)) <= seconds <= 15, "故事板每段最长 15 秒，核对本段时长")
            lead = "依照本段故事板的镜头顺序拍摄，画面中不出现格线、编号或说明文字。"
        if i > 1:
            lead += "段首衔接：" + seg["join"] + "。"
        views = [dict(id=k, description=assets[k]["description"]) for k in ids]
        prompt = model_prompt(lead + seg["prompt"], views, ids)
        target = []
        cited = set()
        for shot in shots[start:end]:
            refs = [ref.strip() for ref in shot["素材"].split(",")]
            primary = "shot" if copy else "board"
            require(
                set(refs) <= set(ids)
                and len(refs) == len(set(refs))
                and any(assets[k]["kind"] == primary for k in refs),
                "镜头必须引用本段已审的分镜图或故事板",
            )
            cited.update(refs)
            line = shot["逐镜提示词"]
            if copy:
                line += f" 口播：{shot['target_voice']}。字幕：{shot['target_subtitle']}。"
            target.append({**shot, "逐镜提示词": line})
        require(cited == set(ids), "有未被本段镜头引用的图片")
        used.update(ids)
        relative = [n for n in boundaries[start : end + 1]]
        scaled = {n: (float(times[n]) - offset) * min(1, seconds / duration) for n in relative}
        scaled[0] = 0
        lines = model_shots({"timestamps": scaled}, target, ids)
        content = "\n".join([prompt, *lines])
        require(not re.search(r"(视频|音频|@video|@audio)\s*\d", content, re.I), "纯图制稿不引用视频或音轨")
        if copy and re.search(
            r"[$€£¥￥₱₹]|(?:USD|CNY|EUR|GBP)\s*\d|\d[\d., ]*\s*(?:元|美元|欧元|英镑|USD|EUR|GBP|dollars?\b|euros?\b|pounds?\b|bucks?\b|pesos?\b|rupees?\b)",
            content,
            re.I,
        ):
            evidence = raw.get("price_evidence")
            require(
                filled(evidence)
                and evidence.strip().lower() not in {"无", "待核", "未知", "待核实", "不详", "none", "tbd", "n/a"},
                "涉及价格时需提供实际报价依据",
            )
        summary = f"第 {i}/{len(segments)} 段 · 原片 {offset:.2f}–{float(times[stop]):.2f} 秒 · 输出 {seconds} 秒"
        if raw.get("price_evidence"):
            summary += "\n报价依据　" + raw["price_evidence"]
        results.append(
            dict(
                images=ids,
                views=views,
                seconds=seconds,
                prompt=prompt,
                storyboard=lines,
                notes=summary + "\n\n" + "\n\n".join(notes[start:end]),
                shots=shots[start:end],
            )
        )
        start = end
    require(start == len(shots) and used == set(assets), "分段须覆盖完整原片，图片清单只列实际采用的图片")
    return results


def check_settings(manifest, params):
    if creative(manifest):
        draft = manifest["draft"]
        raw = json.loads(draft["original"], object_pairs_hook=distinct)
        expected = raw["segments"][draft["part"] - 1]["seconds"]
        require(
            params.get("seconds") == expected
            and all(params.get(k) == draft["settings"][k] for k in ("model", "resolution", "ratio")),
            "分段时长、模型、画幅或分辨率偏离本次制稿",
        )


def prior_attempt(manifest):
    if creative(manifest) and manifest["draft"]["part"] > 1:
        draft = manifest["draft"]
        count = len(json.loads(draft["original"], object_pairs_hook=distinct)["segments"])
        return part_attempt(draft["parent_attempt"], draft["part"] - 1, count)
    return None


def verify_part(manifest, inputs, notes, parts, mode):
    draft = manifest["draft"]
    source = inputs[draft["analysis_video"]]
    ad = manifest["choice"]["ad_id"]
    raw = json.loads(draft["original"], object_pairs_hook=distinct)
    stamp = manifest["timing"]
    clock = dict(stamp, timestamps={int(n): t for n, t in stamp["timestamps"].items()})
    plans = approved_script(raw, manifest["choice"]["workflow"], clock)
    num = draft["part"]
    require(type(num) is int and 1 <= num <= len(plans), "分段编号无效")
    plan = plans[num - 1]
    require(
        isinstance(draft.get("settings"), dict)
        and all(filled(draft["settings"].get(k)) for k in ("model", "resolution", "ratio")),
        "缺少已核对的模型参数",
    )
    require(
        mode == "reference"
        and source["role"] == "ad"
        and source["ad_id"] == ad
        and raw["source_sha256"] == source["sha256"] == draft["source_sha256"]
        and raw["run_id"] == draft["run_id"]
        and manifest["choice"]["attempt_id"] == part_attempt(draft["parent_attempt"], num, len(plans)),
        "分段来源或送审编号错误",
    )
    require(
        all(plan[k] == draft[k] for k in ("images", "prompt", "shots"))
        and plan["views"] == manifest["views"]
        and notes == heading(manifest) + "\n\n" + plan["notes"]
        and parts == [plan["prompt"], *plan["storyboard"]],
        "分段原稿、图序、台词或提示词不符",
    )
    for ref in plan["images"]:
        image = inputs[ref]
        require(
            image["role"] == "reference_image"
            and image["sha256"] == raw["assets"][ref]["sha256"]
            and image.get("ad_id") in ((None, ad) if raw["assets"][ref]["kind"] == "product" else (ad,)),
            "本段制稿图与已审原件不符",
        )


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
    if creative(selection):
        require(sources["videos"] == [] and sources["audios"] == [] and sources["images"]
                and filled(draft.get("analysis_video")), "纯图制稿只发送选中的图片和文字")
    elif local(selection):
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
    if creative(manifest):
        verify_part(manifest, inputs, notes, parts, mode)
    else:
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
