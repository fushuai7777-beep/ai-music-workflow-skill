# 版本、听审与交接

按需阅读：[双稿](#双稿)、[版本](#版本)、[听审](#听审)、[归档](#归档)、[交付](#交付)、[MV](#mv)。素材推荐见 [制作人素材库](producer-library.md#召回与判断)。

下文 `P` 是安装目录的 `scripts/project.py` 绝对路径，`D` 是已确认的单首目录。输入文件使用独立 UTF-8 文本，例子为虚构数据；不把指令、签名链接、凭据、完整接口响应或收件人写入。每次写操作要读回 JSON 并检查退出码。只讨论创意、提示词时不用建项目。

Windows 中文终端或管道建议用 `python -X utf8 -I -S`。换对话先执行 `python -X utf8 -I -S P status --project D`，从本地记录继续，不凭上一次回复重试生成、下载或发送。

## 双稿

- 人声新歌默认登记两份：`SUNG` 是带段落标签的送唱文本，`DISPLAY` 是正式展示词，纠音不改正式字。两者相同且已确认时可传相同文件。将合法重复逐次展开，按实际唱句一行对一行；空行、单独占一行的 `[标签]` 或 `【标签】` 不计入行号，不要夹带“主歌一”等无括号的标题。保存前逐行比对，有分段或语义疑问时停下确认。
- `CUES` 可省略。用私人清单的稳定编号，或本曲局部代号；例 `{"items":[{"line":3,"ref":"local01","target":"huan2"}]}`。一处重复三次，分别标三个行号。无需把整张私人清单复制到项目。批准同时绑定送唱稿、正式稿和提示清单的哈希；改任何一份都新建歌词版本。
- `status.pronunciation` 按歌曲 ID 和行号列出差异行及标注行。`not_submitted` 未送唱；`submitted_pending_listen` 已提交；`text_confirmed_pending_listen` 文本一致但发音待验；`correct/misread/unsure` 只来自专项听审。获准维护私人误读表时同步新增证据，区分“用户反馈、已尝试、文本一致、实际听到”。不把旧条目或整曲点赞自动升级为已纠正。

```text
python -I -S P add-lyrics --project D --file SUNG --display-file DISPLAY --pronunciation-file CUES
python -I -S P approve-lyrics --project D --lyrics-id LYRIC_ID --approval-file APPROVAL
```

旧单稿仍可回读和本地归档，不能假定某一稿就是正式词。旧定稿做 MV 或外发正式词前先找对应版本，缺角色不替补、不改原哈希、不假造新批次。仅有原始材料时可走人工核对的独立交接流程，明确未生成脚本交接包。

## 版本

本地 ACE Music Flash 另见[本地专用流程](ace-local.md)。`platform=ace_local` 的 A/B 按原回执、工作区及种子核实，由 `submit` / `sync` 登记，不手写 Suno 回执。原生 ABC 可作创作证据，不能当作音频听审结果。下方为 Suno 示例。

新 Suno 批次在平台上核实工作区后传 `--context-file CONTEXT`。这是本地审计记录，不是任意拼接的接口参数；实际能力按当前工具定义。`platform` 固定 suno；`operation` 可为 custom、cover、extend、add_vocals、add_instrumental；custom 不带源，其他带 `source_id`。`voice_id` 和三个 0-1 滑杆只填实际明确设置的项，0 不等于留空。不能从存档提示词推断 Voice ID。

```json
{"platform":"suno","workspace_id":"observed_workspace","operation":"cover","source_id":"observed_source","controls":{"weirdness":0,"audio_influence":1}}
```

人声优先使用 `--from-approved`：PACKAGE **省略** lyrics 字段，保留 title、style、lyrics_id、instrumental=false，直接用批准文本（含末尾换行）。也可不用此开关，逐字提交完整包；器乐模式及历史补登记始终传完整包。人声、来源、风格、操作和费用边界先按当次要求确认。制作包和上下文都要回读。

```text
python -I -S P prepare-batch --project D --package-file PACKAGE --from-approved --context-file CONTEXT --authorization-file AUTH
python -I -S P check-generation --project D --batch-id B
python -I -S P record-submission --project D --batch-id B --observation-file BEFORE
```

有关联素材时按主流程为这三步传 `--library LIBRARY`。BEFORE 是 `{"status":"uncertain","song_ids":[],"evidence":"本次操作的实际准备事实"}`。本地预检不是生成。首次写入 uncertain 成功后才允许执行本批唯一一次授权调用；恢复或超时不重发。回执完整后再登记 AFTER：

```json
{"status":"submitted","song_ids":["zFirst","aSecond"],"variants":{"A":"zFirst","B":"aSecond"},"workspace_id":"observed_workspace","evidence":"按实际回执记录标签，并在已核实工作区回读全部歌曲"}
```

```text
python -I -S P record-submission --project D --batch-id B --observation-file AFTER
python -I -S P resolve-version --project D --batch-id B --label A
```

- 标签必须来自已展示并确认的顺序或明确回执，逐一对应本批全部 ID。没有标签则省略 variants，按完整 ID 操作；不能凭列表第一个、文件名、点赞时间或排序推断。已知 ID 但工作区尚未全部验证时省略回执 workspace_id；核实后用同一组 ID 补证据，不重生成。工作区不符保留现场，不擅自移动。
- 旧清单可以在 resolve-version 或 compare-takes 加 `--receipt-file RESULT`，只读本地原回执，要求 batch_id 一致、clips/songs/results 三选一，每条给 id 或 song_id 和 version 或 label；整批集合和标签要一一对应。例 `{"batch_id":"B","songs":[{"label":"A","id":"zFirst"},{"label":"B","id":"aSecond"}]}`。不能把无标签的排序补写成回执。
- 原批次同一组 ID 倒序回放不改变映射；不同批次认领同 ID、相互冲突的标签或已报错的来源都需人工核对。具体中断保护见 [Suno 流程](suno-workflow.md)。

## 听审

只处理用户指定、明确允许的歌曲。本地 Flash 只用已授权的本机音频和本地证据，不能为分析而发给 Suno；只有谱时不做音频听审。仅针对 Suno 来源，核对当前宿主工具、平台权限及分析范围后，按 [MCP 对照](suno-mcp-map.md) 获取 `audio_analysis` 和 `audio_lyrics_alignment`。终态不可用时停止，部分结果标出缺失。无工具也可用已提供的合法时间数据；不要为核听自动上传、生成或付费。此听审脚本不联网、不做语音识别。

把返回内容精简为下列本地格式，单位为秒；标签为字符串列表，字段不存在就省略，不能编造空缺的证据。words 按时间顺序，需要 text、start、end、success，估算位置保留 false。没有可靠时间的词不能凭空配时。可按实际内容补 `analysis.beats`，如 `[{"time":0.5,"bar_position":1}]`。只传文字/时序/曲目，不传临时链接。

```json
{"song_id":"zFirst","duration_s":184.3,"analysis":{"bpm":86,"key":"D minor","time_signature":"4/4","terms":["piano"],"labels":["pop"],"sections":[{"start":0,"end":9.4,"label":"A"}]},"words":[{"text":"风","start":9.4,"end":9.8,"success":true},{"text":"吹","start":9.9,"end":10.3,"success":false}]}
```

```text
python -I -S P record-listening --project D --evidence-file EVIDENCE
python -I -S P compare-takes --project D --batch-id B --targets-file TARGETS
```

- 每首单独记录。按返回的 `checklist_path` 打开中文核对单，分段看正式词、送唱词、时间和待核点。可选 `returned_lyrics` 仅填平台实际回显全文。`audition` 可填 `[{"line":3,"result":"misread","evidence":"用户复听后指出的位置和实际读音"}]`；结果仅 correct、misread、unsure，不能从文本或打分推断。补充复听时携带最新完整的分析及时间轴；历史记录保留，当前对比和 MV 用该首最新记录，未更新的单行听审结论保留。
- TARGETS 只写本曲要求；无具体指标传 `{}`。例 `{"bpm":86,"tolerance":2,"key":"D minor","time_signature":"4/4","instruments":["piano","flute"],"pause_before":[{"line":12,"min_s":0.6}]}`。拍号和调性按文本比对（不自动判断等音调），默认速度容差 ±2。乐器按标签精确匹配，not_tagged 不说明没有演奏。没有数据标 unknown。只看每版与要求的差异和需要复听的位置，不自动选定稿。
- 对齐按整曲字符顺序估计，忽略空格和符号，重复的字句可能错位。`partial / unaligned / extra_spans` 是漏句或重复的疑点，`estimated` 是估算，`pause` 是唱句间空隙，不代表伴奏全停；对照实际音频复听。仅在逐行人工确认时间轴后才填 `timing_confirmation`，说明实际核对依据。冲突、漏行、估算、重叠或文本不符不自动导出正式字幕。

## 归档

按已选歌曲的完整 ID 和候选 UUID 选择所需格式；本地 Flash 的 export 已登记候选，不重复添加；其他来源按主流程 add-candidate。之后共用 review、archive。核对选中版本的来源、嵌入标识、格式、时长和哈希。MP3 逐帧检查，WAV 检查 PCM 长度和可读元数据，不做完整解码或听感判断。跨格式差值超过 250 ms、识别出不同歌曲 ID、缺指定格式会拦截归档。缺少标识时可做本地快照，但 `media_status=needs_review`，不能直接交付或出 MV。

需要人工核验时，先对照平台源、下载回执与本地音频，确认所有选中文件属于同一录音。在 DECISION 里明确 `identity_confirmations`，如 `[{"song_id":"zFirst","candidate_ids":["selected_mp3","selected_wav"],"evidence":"实际复核依据"}]`，列齐同歌本次选定的 UUID。不能虚填、不能覆盖硬冲突；重新 review 并另做 archive。不能用接近的时长替代核实。

`status.current_archive_id` 是本次可用快照。`archive_outdated=true` 说明选曲、格式或审核记录改变，旧快照保留，不能冒充当前交付。旧清单没有来源核验时 media_status 为 not_checked，须复核。`delivery_status=archived` 仅代表本地归档，不代表邮件送达。

补下载后如果仍提示 `missing_formats`，先看 `status.available_unselected`。它只列同一歌曲 ID 下已登记、尚未选中的所需格式和候选 UUID。确认后重新 `review`，把本次仍要的旧候选和补入的新候选一起列齐，再 `archive`。不要自动换版本，也不要重复扣点下载。

## 交付

仅在用户要求对外交付且对应授权有效时，按本机私人规则核实本次收发对象，先查既有回执、平台附件含编码的大小限制和可用通道。脚本只准备本地文件与状态；不会登录或发送。不要把历史归档、项目清单、原始核对单、库笔记或私人规则作为附件。

```text
python -I -S P prepare-delivery --project D --archive-id ARCHIVE --plan-file PLAN
python -I -S P record-delivery --project D --delivery-id DELIVERY --event-file EVENT
```

- PLAN 示例 `{"approval":"用户本次交付的真实批准","include":["audio","display","sung","style"],"max_bytes":15000000,"summary":"适合本次交付的简要制作记录"}`。include 只列批准项；audio 是当前归档全部选定歌曲和格式。summary 选填，仅可含核准的外发文字。max_bytes 是本次已核实的附件净载荷预算，并非平台统一上限。不能仅凭可打包就发送。
- `awaiting_split_approval` 时读取 `status.split_pending`，告知 `message_count` 预计封数、`pending` 内的文件名和卷数；没有大文件也可能需要分封。此时只保存原请求，不生成附件。得到同意后以项目目录拼接 `request_path` 得到 SAVED_PLAN，用单独 UTF-8 文件 APPROVAL 记录本次批准，执行 `python -X utf8 -I -S P prepare-delivery --project D --archive-id ARCHIVE --plan-file SAVED_PLAN --split-approval-file APPROVAL`。不要直接改留存的请求。请求校验失败先复核，不沿用批准。
- 只分原始 WAV，按 part001 起连续二进制拼接后核对 source_sha256，不转码。其他单件超限停下。按 plan.json 的 messages 和 attachments 附件白名单逐封核对，不附 plan.json。相同计划恢复原状态；同曲另一次交付需核实历史并在获新批准时提供 repeat_approval，不得绕过未决记录。
- 发送前检查 `status.dispatch_status`、逐封状态和实际收发对象。首次实际发送动作前记录 `{"message":1,"state":"uncertain","evidence":"本次已核对的对象和附件范围，不含邮箱"}`；已是 uncertain 只核对，不重复发。接口返回发送回执时记录 sent 并带 receipt_id；查已发送、下载并核对该封实际附件后才记录 verified，带相同 receipt_id 和实际 `attachment_sha256` 数组。只有收件人确认才记 received。所有事件都带 message、state、evidence。证实未发才可记 not_sent，重试另需 retry_approval 并先重记 uncertain。
- `partial` 表示分封进度不同。`repair_files` 先核对本地损坏；`legacy_unverified` 表示旧归档缺少统一交付证据。任何未决封先核实再开始下一封。无论 not_planned 还是历史状态都不能推断“从没发过”。外部动作按当前宿主规则和私人约定单独执行。

## MV

```text
python -I -S P mv-handoff --project D --archive-id ARCHIVE --request-file REQUEST
```

REQUEST 只含 `{"song_id":"zFirst","intent":"经确认的创作意图及画面方向"}`。选中并核实的母带优先 WAV，保留正式词、送唱稿、可用听审数据与文件哈希。`handoff.json` 记录时长、来源和时间轴状态；两种稿用途不可混淆。时间轴与母带时长冲突会停止；没有人工确认时只交接待核数据，不生成 SRT。确认后使用正式词出字幕。将交接目录给 MV 制作流程，仍需实听、校准字幕和分镜审核；不自动生成画面。
