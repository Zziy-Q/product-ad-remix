# Product Ad Remix · 电商商品换款与广告复刻

把现有的商品页和视频广告改成新款。**Product Ad Remix** 是一套面向跨境电商的 Codex Skill 和 Python 工具。用同一组商品图核对落地页、UGC 口播和视频分镜，提前找出旧款零件、错误操作和不适用的卖点。

> A Codex skill and Python toolkit for adapting product images, landing pages and UGC video ads to a new product. Review each shot, localize voiceover and subtitles, and check the exact inputs before video generation.

[五种制稿方式](#第三步怎么选) · [安装和自测](#安装和自测) · [开始一次换款](#开始一次换款) · [业务流程图](#业务流程图) · [时序图](#时序图) · [版本和回退](#版本和回退)

**第一次使用**　按[安装和自测](#安装和自测)查看五种方式，在 Codex 中输入 `$product-replacement` 发起换款。仓库名已更新，技能指令保持不变。

**本地能做什么**　整理素材、登记已完成的图、检查分镜、提取音频、导出待审包。这些步骤可以离线测试。生成新图需要图像工具。提交视频生成还需要另行配置宿主画布和模型渠道，由本人核对本版输入、参数和费用后确认。

## 第三步怎么选

每条广告每次选一项。页面和视频共用同一套定稿商品图，分镜、选图、制稿记录和生成版本按广告分开。选技能决定**怎样准备稿件**，模型和费用在第四步单独核对。

| 想解决的问题 | 选择与来源 | 先审什么 | 视频模型会收到什么 |
| --- | --- | --- | --- |
| 口播带货。保留销售顺序、真人语气与演示节奏 | **UGC Product Ad Recreation**，ChatCut 预置的「UGC 广告复刻」 | 原片截图、动作、台词、卖点顺序和新分镜。需要时补图 | 现有接入要求完整编辑源视频、商品图和提示词。原稿只允许截图时先停下核对 |
| 手拿错部位、开合结构有误，需要逐格改画面 | **爆款复刻工作台**，[alyunzhangu / viral-replica-workbench](https://github.com/alyunzhangu/viral-replica-workbench) | 并排比较原片与新分镜，逐格核对人物接触点和商品状态 | 完整编辑源视频、计划内商品图和提示词。对照拼图留给审阅 |
| 新旧款操作差异大，原片容易把旧部件带回来 | **[本地-爆款复刻](.agents/skills/product-replacement/references/local-replica.md)**，本项目自研 | 有声原片的时间线、定稿商品图、逐镜动作和独立音轨。缺视角回第一步补图 | 商品图、从本条原片提取的 MP3、整片与逐镜文字。零视频附件 |
| 同一条广告换市场、语言、售价或字幕 | **[跨境口播与字幕改编](.agents/skills/product-replacement/references/creative-routes.md#跨境口播与字幕改编)**，源自 [alyunzhangu / gpt6.3-copyVideo](https://github.com/alyunzhangu/gpt6.3-copyVideo/tree/f7086bfdaa499c95a49f4a6853cb2241373e0453/shop-video-remake) | 对照原话、改写理由、币种、目标台词和字幕，按动作审独立竖图 | 本段已审图片及含目标台词、字幕要求的逐镜词。无视频、音频附件 |
| 要先看整段构图、设计切点、检查跨段连续性 | **[分段故事板复刻](.agents/skills/product-replacement/references/creative-routes.md#分段故事板复刻)**，源自 [alyunzhangu / superVideoGenarateFactory2.0](https://github.com/alyunzhangu/superVideoGenarateFactory2.0/tree/30ad222612b66a846b6fcf9c4d0e4d6baa324e27/seedance-storyboard-replication) | 先审脚本，再审每段一张 16∶9 横版故事板。检查首尾动作和衔接 | 本段板放第一张，可加人物图和商品图，合计至多四张，另附本段文字。无视频、音频附件 |

**以煎蛋器为例。** 旧款需要按盖面，新款握前提手合盖后松手。想减少旧面板残留时，选本地制稿。想在生成前检查手指和提手接触的位置时，先看工作台的新旧分镜。若整条成片已经满意，只想修左侧蛋盒，需选带完整编辑源视频的方案，并核对渠道是否支持视频编辑。纯图参考会重画整段，其他细节也可能变化。

[技能清单](项目/接口/送审v1/video_skills.json)保留显示名、来源和版本。ChatCut 原包名为 `ugc-ad-video-recreation`。两项新增入口分别沿用「跨境带货视频复刻」的 `shop-video-remake` 和「Seedance Storyboard Replication」的 `seedance-storyboard-replication`。本项目适配了制稿与送审，不调用上游付费视频服务或公共文件托管。

## 安装和自测

### 只在本地制稿

公开仓库可直接克隆。已在 macOS、Python 3.9.6 下验证。准备 Git、Python 3.9 或更高版本，以及带 `ffprobe` 的 FFmpeg。本地提取 MP3 需要 `libmp3lame`，合成测试另用 `libx264` 和 AAC。脚本使用 Python 标准库。建议保留 Git 标签和软链，方便回退。

已安装 Homebrew 的 Mac 可用 `brew install git python ffmpeg` 补齐缺少的工具。然后在存放代码的目录执行以下命令。

```sh
git clone https://github.com/Zziy-Q/product-ad-remix.git
cd product-ad-remix
git fetch --tags
S=.agents/skills/product-replacement/scripts
python3 -B "$S/production.py" skills
```

输出应包含表中五项及各自来源。在仓根运行以下离线测试。测试使用临时项目和合成素材，不需要模型密钥。

```sh
python3 -B -m unittest discover -s "$S" -q
python3 -B -m unittest discover -s tools -q
```

独立复测会用到 macOS 的 `sandbox-exec` 和系统开发工具。两份送审依赖通过相对软链指向[共用接口](项目/接口/送审v1)，单独拷贝技能目录会丢失依赖。

### 在 Codex 和现有工作区使用

在仓根打开 Codex，使用 `$product-replacement` 或指定[技能入口](.agents/skills/product-replacement/SKILL.md)。已有跨境工作区的用户从该工作区使用，避免在两个副本里同时维护同一批素材。

| 需要的能力 | 还要准备什么 |
| --- | --- |
| 商品图与落地页换款 | 可用的制图工具和实际返回的图片文件。脚本负责计划、收件、核验和预览 |
| UGC 或工作台原版制稿 | 对应的 ChatCut 预置工作流或独立工作台。工具不可用时保留进度，不自动换技能 |
| 无限画布审阅与生成 | 宿主的 `项目/接口/送审v1/haya_flash.py`、`视频工具链/无限画布送审` 及已配置的模型渠道。独立仓不附服务或密钥 |
| 老工作区升级到五项 | 先读[同步和回退说明](.agents/skills/product-replacement/版本记录.md)，再核对[画布兼容补丁](docs/canvas-v1.2.patch)。已经升级的工作区无需重复应用 |

## 开始一次换款

准备参考独立站商品页、一条或多条完整广告原片、目标商品的供货链接或实拍图。明确要卖的颜色、规格及 SKU。每条广告单独编号，原片只读。缺少广告时先做商品图和页面。

可在 Codex 里这样发起任务。

> 用商品换款处理我提供的商品页、广告 A、广告 B 和新款资料。先核对目标变体，做完商品图和落地页，再分别推荐制稿方式。A 重点检查开合动作，B 需要适配法国市场。先交我看差异和分镜，停在待审。

1. **确认商品。** 对照供货资料，记录能证明的结构、颜色、部件和未知项。制作主图、所需视角和使用状态图。活动结构用同机位前后图对照。
2. **替换整页。** 按原站顺序换完轮播和详情图，首版保留版式与文案。再把原页、换款图和商品事实放在一起，列出明确冲突和证据不足的地方。由你决定修改哪些图文及视频卖点。
3. **逐条制稿。** 给每条广告选一项。记录原稿、来源、版本和运行编号。核对镜头时间、动作、画面文字、字幕、口播、环境音和引用图序。若需分段，先核对每段首尾和接缝。
4. **送审和验收。** 在画布核对实际附件、完整提示词、模式、模型、时长、画幅、分辨率与费用。确认后按原任务号取回原始视频。逐镜检查产品、动作、场景、声音和尾帧。保留未加工回片与失败证据。只有通过验收的版本才进入交付，店铺上架和广告投放另行授权。

<details>
<summary>命令行操作示例 · 登记第一条广告</summary>

在仓根设置素材与数据目录。素材路径指向已经保存到本地的真实文件，不能经过软链。每张图片单独登记。把示例文件名换成你的文件名，业务数据放在代码仓库外。

```sh
S=.agents/skills/product-replacement/scripts
INPUT="$HOME/商品资料/示例款"
WORK="$HOME/换款项目/示例款"
python3 -B "$S/production.py" init "$WORK" --name 示例款 --variant 白色
python3 -B "$S/production.py" batch "$WORK" batch1 --kind first
python3 -B "$S/production.py" import "$WORK" batch1 page --role landing --source "$INPUT/原站图.jpg"
python3 -B "$S/production.py" import "$WORK" batch1 product --role product --source "$INPUT/商品图.jpg"
python3 -B "$S/production.py" import "$WORK" batch1 ad1 --role ad --ad-id A --source "$INPUT/广告A.mp4"
python3 -B "$S/production.py" verify "$WORK" batch1
```

查看核验结果里列出的缺件。按[图片生产说明](.agents/skills/product-replacement/scripts/README.md#图片生产与离线演练)配置视角与页面位置。用 `workflow.py plan` 建计划，逐个执行 `next` 和 `receive`，最后执行 `preview`。中断后从 `next` 继续。

根据本次选择使用[ChatCut 或工作台收件](.agents/skills/product-replacement/scripts/README.md#记录本次技能选择)、[本地原声制稿](.agents/skills/product-replacement/references/local-replica.md)或[跨境改编与故事板制稿](.agents/skills/product-replacement/references/creative-routes.md)。工具会导出 `request.json`、`manifest.json` 和实际附件。前者包含送审请求，后者用于复核来源和分镜。新两项按 `01/`、`02/` 分目录保存。

在已接入的宿主仓根，用 `python3 -B 项目/接口/送审v1/haya_flash.py review /实际待审目录/request.json` 打开本次送审。导出和打开待审包均不会提交生成。

</details>

## 业务流程图

同款商品共用前两步。第三步开始，每条广告独立制稿。下图按模型实际收到的附件区分五种方式。

```mermaid
flowchart TD
    I["参考落地页 · 广告原片 · 目标变体资料"] --> P["01 核对实物，制作主图、视角图与状态图"]
    P --> L["02 整页换图后列差异，由用户确认图文与卖点"]
    L --> C{"03 本条广告选哪一种制稿方式？"}
    C --> V["UGC 广告复刻 / 爆款复刻工作台<br/>完整源视频、商品图与逐镜词"]
    C --> A["本地-爆款复刻<br/>商品图、原片 MP3 与逐镜词"]
    C --> B["跨境口播与字幕改编 / 分段故事板复刻<br/>逐段核准图片与目标文字"]
    V --> Q["核对原稿、镜头、声音、图号与实际附件"]
    A --> Q
    B --> Q
    Q -->|缺商品状态图| P
    Q -->|资料完整| R["04 无限画布展示本版完整请求和费用"]
    R -->|本人确认本版| G["按原任务号取回未加工视频"]
    G -->|还有下一段| R
    G -->|全部收片| T{"逐镜验收是否通过？"}
    T -->|失败，记录时间码并决定返修| C
    T -->|通过| D["交付商品页资料、原始视频与验收记录"]
```

<details>
<summary>展开 OpenUI 业务流程原图 · 本地-爆款复刻</summary>

[![业务流程详图，含参考图准备、页面替换、第三步输入和画布验收](docs/diagrams/business.png)](docs/diagrams/business.png)

</details>

## 时序图

以分段故事板为例。原片不超过 17 秒时用一段，其中超过 15 秒的内容会压到 15 秒。超过 17 秒且不超过 30 秒时，选完整动作结束处切成两段，每段原片 5 至 15 秒。每段单独核价、确认和保存，不自动拼片。

```mermaid
sequenceDiagram
    participant U as 用户
    participant P as 商品换款
    participant I as 制图工具
    participant S as 所选技能
    participant C as 无限画布
    participant M as 视频渠道
    U->>P: 商品页、广告与目标商品
    P->>I: 依实物制作视角图，再按原版式换图
    I-->>P: 定稿参考图与整套页面图
    P-->>U: 展示首版与差异清单
    U->>P: 确定图文改动，按广告选技能
    P->>S: 本条原片、定稿图与核准卖点
    alt 跨境改编或分段故事板
        S-->>U: 审脚本、目标台词或剧情切点
        S->>I: 准备独立竖图或本段横板
        I-->>S: 按段返回图片
        U->>S: 确认本次图稿
    else 本地制稿
        S->>S: 逐镜选图，从本条原片提取 MP3
    else UGC 或工作台
        S->>S: 核对原版分镜和完整编辑源视频
    end
    S-->>P: 原稿、逐镜词与附件顺序
    loop 每份待审包依次处理
        P->>C: 交接核对清单与实际请求
        C-->>U: 展示附件、提示词、参数和预估费用
        U->>C: 本人确认本段本版
        C->>M: 只提交确认过的模型输入
        M-->>C: 返回任务号
        C->>M: 按原任务号查询进度
        M-->>C: 返回本段原始视频
        C-->>P: 保存原件和版本记录
    end
    P-->>U: 逐镜对照、验收结论和交付资料
```

<details>
<summary>展开 OpenUI 时序原图 · 分段故事板复刻</summary>

[![时序详图，含用户审板、两段交接与逐段确认](docs/diagrams/sequence.png)](docs/diagrams/sequence.png)

</details>

## 验收与恢复

- **换款检查。** 按实际动作对齐原片和回片，检查每次入镜、切镜、遮挡和开合后的部件。原声作参考仍可能变声或丢失提示音，字幕也可能生成错误。逐句听、逐帧看，保留原始输出。
- **分段检查。** 上一段已收片才送下一段。比较切点两边的手势、商品状态、数量、机位和声音。记录每段任务号。超时先查原单，避免重复提交。
- **需要返修。** 指定完整版本和时间范围，保留原稿和历史记录。首次换款用 `first`，指定返修用 `revision`，从原始输入隔离复测用 `retest`。换技能、改参数或主动重试都另建尝试并重新确认。
- **数据边界。** 原片、商品图、音频、回片、待审包和密钥放在仓库外。不要把含业务路径、素材信息或原稿的清单提交到 Git。仓库中的两张图片只展示流程。

## 版本和回退

| 版本 | 保留的能力 |
| --- | --- |
| [v1.2](https://github.com/Zziy-Q/product-ad-remix/tree/v1.2) | 五项制稿、图片与脚本核对、分段送审 |
| [v1.1](https://github.com/Zziy-Q/product-ad-remix/tree/v1.1) | 增加本地-爆款复刻，用商品图和独立原声音轨制稿 |
| [V1.0](https://github.com/Zziy-Q/product-ad-remix/tree/V1.0) | 初始两项，UGC Product Ad Recreation 和爆款复刻工作台 |

[版本更新与回退步骤](.agents/skills/product-replacement/版本记录.md) · [技能原文](.agents/skills/product-replacement/SKILL.md) · [命令与字段](.agents/skills/product-replacement/scripts/README.md) · [项目词典](.agents/skills/product-replacement/项目词典.md)

本地运行目录和独立 Git 仓分开维护。切换标签只改变代码副本。要切换工作区，先预演同步、保存备份，再按回退说明重载空闲画布。
