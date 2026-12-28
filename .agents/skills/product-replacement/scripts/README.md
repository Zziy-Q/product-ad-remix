# 生产清单工具

使用 Python 3 运行 `production.py`。工具只归档本地材料和生成画布草稿，不调用模型。

```sh
python3 -B production.py init 项目目录 --name 商品名 --variant 目标变体
python3 -B production.py batch 项目目录 batch1 --kind first
python3 -B production.py import 项目目录 batch1 page --role landing --source /绝对路径/页面资料
python3 -B production.py import 项目目录 batch1 product --role product --source /绝对路径/商品资料
python3 -B production.py import 项目目录 batch1 ad1 --role ad --ad-id A --source /绝对路径/广告原片
python3 -B production.py verify 项目目录 batch1
```

## 记录本次技能选择

执行[第三步的选择规则](../SKILL.md#3-视频分析技能选择)。用户明确选择后，助手把选择写入本次计划的 `choice` 对象。使用 `project.json` 中的 `project_id` 和本次导出的 `batch_id`、`ad_id`、`attempt_id`。运行 `python3 -B production.py skills` 查看原名和来源。将 `workflow` 设为 `chatcut-ugc`（UGC Product Ad Recreation）、`workbench`（爆款复刻工作台）、`local-replica`（本地-爆款复刻）、`shop-video-remake`（跨境口播与字幕改编）或 `seedance-storyboard-replication`（分段故事板复刻），将 `confirmed` 设为布尔值 `true`。不得根据推荐或上一单自行填写。

**正式制作。** 先核对用户答复，程序不能代读聊天或证明外部工具确实运行。选择计划包含 `choice`。ChatCut 和工作台路线在 `videos` 中把编辑源视频排第一。本地路线只填写 `analysis_video` 原片编号，并按[本地完整流程](../references/local-replica.md)制稿。使用下列命令时，商品图及页面已准备完毕，示例广告为 A，尝试号为 01。正式计划省略 `rehearsal` 或设为布尔值 `false`。

```sh
python3 -B production.py select 项目目录 batch1 --ad-id A --attempt-id 01 --spec 选择计划.json
```

程序从[技能清单](video_skills.json)保存来源及版本依据。选择记录在批次内的 `choices/A/01.json`。按同一次尝试恢复时使用原记录。换技能、新生成或重试须重新选择，使用新尝试号和新分镜任务编号。

**本地路线。** `local_replica.py` 自动做后续收件和导出，保留本批 `local-replica/广告/尝试` 目录中的原稿、制稿记录与计划。分析原片只用于核对，不进入请求附件。

**跨境口播与字幕改编、分段故事板复刻。** 选择时同样登记 `analysis_video`。按[独立图与故事板制稿](../references/creative-routes.md)审图，使用 `creative_routes.py` 编译一份或多份待审包。每段单独送审，无视频或音轨附件。

**ChatCut 和工作台收件。** 只运行选中的工具取得原稿与逐镜方案，保留实际工作记录。将选择命令返回的 `choice`、`video_skill`、`source_sha256` 原样保留在制稿记录 JSON 中，补齐下表字段。两份文件分开保存。

| 制稿记录字段 | 取值 |
| --- | --- |
| `run_id` | 所选工具实际执行编号或可追溯的工作记录编号，批次内唯一，不含首尾空格 |
| `original_sha256` | 收到本次工具原稿时记录的 UTF-8 文件原始字节 SHA-256 小写摘要。可用 `shasum -a 256 工具原稿.txt` 核对。保留换行，不用待核文件反填丢失的来源 |
| `prompt`、`shots` | 本次总提示词和下文的逐镜数组。图号与时间码由程序补入，原文另存 |
| `videos`、`images`、`audios` | 实际提交顺序的素材编号数组。没有单独音频时填空数组 |

```sh
python3 -B timeline.py 项目目录 batch1 A ad1 shotA01 --draft 制稿记录.json --original 工具原稿.txt
python3 -B production.py export 项目目录 batch1 --ad-id A --attempt-id 01 --out 输出目录 --spec 正式计划.json
```

正式计划沿用本次选择、总提示词和素材顺序，补齐拟提交的模型、参数和预算。程序按广告与尝试号查找已登记分镜，在收件、导出、画布导入和确认时分别复核。原稿与最终提示词并排展示。技能来源、原稿与对照说明不另发给模型。校验只能证明登记后的材料相符，来源仍由操作者对照真实运行记录核实。

**纯离线演练。** 单独用 `--notes` 和演练计划，不登记正式选择。正式导入不接受演练分镜。

以下是演练计划。素材编号对应 import 或制图任务编号。用户提供的音频可填写 audios 数组。指定返修用 revision_video 登记用户点名的完整版本。需要动作参考时用 motion_reference 另行登记，按顺序放在编辑源视频之后。模型、规格和预算需填本次实际值。

```json
{
  "model": "实际模型名称",
  "ratio": "9:16",
  "resolution": "480p",
  "seconds": 19,
  "prompt": "整片共用要求",
  "images": ["hero"],
  "videos": ["ad1"],
  "rehearsal": true
}
```

导出目录包含 request.json、manifest.json 和实际送审文件。重复运行时同名同内容复用，不同内容拒绝覆盖。产品图片是否同款、视角是否完整及商品证据是否充分，仍需人工核对。导出成功不代表可付费生成。

在同一画布演练视频编辑时，用独立尝试号导出下列计划。将 `seconds` 改为源片实际时长向上取整，`images` 和 `videos` 填本批编号。总提示词中的“视频1”会转换为 `@video1`，图号由程序根据实际上传顺序写入总提示词和逐镜提示词。正式申请的 `max_usd` 只填本单获准的美元上限，勿沿用 Haya 人民币预算。

```json
{"mode":"edit","model":"byteplus/dreamina-seedance-2-6-flash-261215","resolution":"480p","ratio":"adaptive","seconds":6,"videos":["ad1"],"images":["hero"],"prompt":"将视频1中手里的水杯换成产品图所示的白色杯子。保留手的位置、遮挡和转动。","rehearsal":true}
```

## 记录生产任务和产物

每个视角、原站图片位置和广告分镜各建一条任务。先登记所需原始资料，再建任务。页面换款任务关联对应原站图和产品参考图任务。分镜任务关联当前广告的分析原片或编辑源视频。

```sh
python3 -B production.py task 项目目录 batch1 view1 --kind product_view --depends input:product --description 正面参考图
python3 -B production.py task 项目目录 batch1 page1 --kind page_image --depends input:page --depends task:view1 --description 原站第一张换款图
python3 -B production.py task 项目目录 batch1 shot1 --kind shot_list --depends input:ad1 --ad-id A --description 广告A逐镜拆解
python3 -B production.py task-status 项目目录 batch1 page1
python3 -B production.py complete 项目目录 batch1 view1 --source 项目目录/batches/batch1/outputs/view1.png
```

状态为 pending 时等待实际文件。依赖未完成显示 blocked，产物或依赖变化显示 stale。产物须保存在本批 outputs 目录，不得使用软链。图片登记时用 ffmpeg 完整解码，分镜文件检查 UTF-8 且非空。重复登记相同文件会复用记录。已有产物发生变化时保留记录，另建新任务重新登记。

工具不调用会话内的生图工具。准备好任务后，由助手通过可用工具生成，保存真实结果并调用 complete。程序检查文件和依赖，不能判断产品外观、页面内容或分镜质量是否正确。生成结果如需用于视频送审，还要按上文 import 为 reference_image。导出会要求每张参考图对应本批已完成的产品参考图任务，且当前广告有已完成的分镜任务。缺失或失效时拒绝导出。

## 图片生产与离线演练

在脚本目录执行。先登记原站图片、商品实物资料及每条广告原片。下例用一张主图和一个页面位置展示格式。实际视角和页面位置按商品及原站补齐。

```json
{"evidence":[{"id":"product","use":"structure","note":"整机轮廓与部件位置"}],
 "views":[{"id":"hero","product":"product","description":"斜前方主图"}],
 "pages":[{"id":"page01","landing":"page","views":["hero"]}],
 "facts":"已核对的目标变体特征","copy":"本版页面文案"}
```

```sh
python3 -B workflow.py plan 项目目录 batch1 配置.json
python3 -B workflow.py next 项目目录 batch1
python3 -B workflow.py receive 项目目录 batch1 hero 主图.png
python3 -B workflow.py receive 项目目录 batch1 page01 换款图.png
python3 -B workflow.py preview 项目目录 batch1
```

此处进入[正式选择与收件](#记录本次技能选择)。仅离线演练时，改用下列命令和演练计划。

```sh
python3 -B timeline.py 项目目录 batch1 A ad1 shotA
python3 -B timeline.py 项目目录 batch1 A ad1 shotA --notes 分镜.json
python3 -B production.py export 项目目录 batch1 --ad-id A --attempt-id 01 --out 输出目录 --spec 计划.json
```

时间线的 `cut_candidates` 是画面突变的候选帧号，从 0 起算。登记分镜后，`unmarked_cuts` 提示尚未单列的候选帧，人工核对转场和尾镜。旧时间线没有做此检测时返回 null。

在配置的 `evidence` 数组中逐张登记商品实物资料，单张也要说明能证明什么。用途可选 `structure` 整机结构、`color` 颜色、`detail` 部件、`exclude` 排除。每项说明取用范围或排除理由。视角的 `product` 必须指向结构图。脚本按用途安排参考图，排除项不进入图像工具。

每张页面图只依赖 `views` 中列出的参考图。首次完成整套图后，`workflow-complete.json` 记录任务范围，交付验收另行记录。随后拆镜和导出只核对本条广告的实际依赖，导出清单只列本次上传文件。用 `production.py verify` 单独检查整批。计划写入中断后重跑 `workflow.py next` 恢复缺失任务。

每次根据返回的提示词和图片路径，由助手调用内置图像工具，实际结果交给 `receive`。视角图自动登记。预览完成后填写 `differences.json`，再逐条审片。分镜文件是按顺序排列的数组，结束帧不含在本镜内，末镜结束帧等于原片总帧数。无对应内容时填“无”。素材填视角编号，多项用英文逗号分隔。没有商品且无需替换的镜头可将素材和替换都填“无”。

总提示词写入计划的 `prompt`。每镜必填“逐镜提示词”，只写目标画面。两处均由程序按上传顺序补产品图号，总提示词附视角说明，逐镜提示词附时间码。完整分镜表进入 `notes`，仅目标指令进入 `storyboard`。旧分镜缺少逐镜提示词时，另建批次重新登记，历史记录只读。

```json
[{"end_frame":124,"画面":"商品全貌","运镜":"推进","动作":"展示商品","保留":"背景","替换":"旧商品","画面文字":"无","字幕":"无","口播":"无","中文":"无","环境音":"保留","素材":"hero","逐镜提示词":"沿原机位推进，展示新商品正面，保持桌面和背景。"}]
```

导出后用仓根的 `项目/接口/送审v1/haya_flash.py review` 加上输出目录中的 `request.json` 路径送审。确认前核对画布实际输入。演练设置 `rehearsal: true`。主动重跑更换尝试号与输出目录。

独立复测由新会话从核准的原始资料建批次。配置、分镜和待收件图片放在本批目录。用 `python3 -B isolated.py 项目目录 批次 workflow next` 等方式在 macOS 沙箱中运行，工具名后接原命令中除项目目录和批次以外的参数。视频拆解示例为 `python3 -B isolated.py 项目目录 批次 timeline A ad1 shotA`。沙箱限制本地脚本读取其他批次、用户目录和外盘资料，并禁止联网。图像工具及助手会话另行隔离。沙箱不能证明初始登记的来源正确，须与三类原始资料核对。
