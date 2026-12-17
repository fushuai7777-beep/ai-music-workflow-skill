# 本地 ACE Music Flash

仅适用于本机已部署的 ACE Music Flash 0.1.2。只要文字就不调用引擎。这里不使用 Suno、ACE Music 云端 MCP、OAuth、浏览器自动化或云端积分。用户明确指定其他引擎时按相应规则另办，未决批次不能绕过。服务程序、权重和独立部署的依赖不在 Skill 里。

## 选择动作

| 用户要什么 | operation | 本次结果 |
| --- | --- | --- |
| “先写个谱看看，别唱” | `score_only` | 只生成原生 ABC 文本谱，不请求音频 |
| “按这份谱唱两版” | `score` | 使用单独确认的 ABC 输入，按所批数量渲染 |
| “本地从头做歌” | `compose` | 一次请求从文本出谱并合成，保留原生谱 |

按谱试唱≠音频 Cover，不承诺精确锁定音色、人声咬字、所有音符或时长。只有音频、指定云端 Voice、局部换副歌旋律、分轨或训练人声，不能假装已由这个入口完成。先明确实际可用的原生谱与创作目标。改谱保留原件，只改副本，逐段比对；只要出谱就停在谱，不顺带试唱。

## 连接与查找

`P` 和 `L` 分别换为本 Skill 的 `scripts/project.py` 和 `scripts/ace_local.py` 绝对路径，`D` 是已确认的单曲项目。所有大写占位符都换成真实路径或上步返回的 ID；含空格时加引号。在需要的环节执行对应命令，不整段盲跑。输入文件使用 UTF-8，命令成功读回 JSON；非零退出先查原因。

```text
python -I -S -B -X utf8 L health
python -I -S -B -X utf8 L workspace --name TITLE
python -I -S -B -X utf8 L list --workspace-id WS
python -I -S -B -X utf8 L show --workspace-id WS --song-id SID
```

- 连接固定为 `127.0.0.1:23765`，不跟随重定向，不要求密钥。确认 `platform=ace_local`、版本、设备和状态。服务未开时提示启动已部署的本地服务；不扫端口、不自动安装或降级。生成需要 `readiness=ready` 且 `busy=false`。模型预热或队列占用时等待或报告，不能打断他人任务。
- 只查工作区无需新建歌曲项目。按标题精确匹配。零匹配为 `workspace_missing`；重名为 `workspace_ambiguous`，用返回的候选 ID 请用户核对，追加 `--workspace-id WS` 复核。列表有 `more` 时按已读条数累计传 `--offset N`。点赞（rating 为 1）或标题仅是线索，需锁定唯一会话 ID 和工作区。
- 默认不输出歌词、caption、谱或可能来自首句的标题。仅当用户允许当前助手读取相应内容时，才用 `list --titles`、`show --include-text`（含歌词、caption 和标题）或 `show --score`（含谱）。本地合成不等于对话内容也留在本机。查本地歌曲不用 Suno 工具，缺原生谱不自动转录。
- 已有项目先跑 `P status --project D`，核对未决状态。新项目先依 [主流程](../SKILL.md) 确认总目录、歌名、段落、发音、展示词和批准送唱稿。先用 `L workspace --project D` 复用同名工作区，已有本地批次会锁定原 WS；已改名或丢失时停止查证，不创建替代项。确无匹配且本次已获准创建时，才运行 `L workspace --project D --create`。遇到重名、超时或返回异常先回查，不另建同名工作区。

若要用本机点赞版的谱再唱，先核对来源和授权。在同一项目直接存谱，无需在对话中复述，也不要复制 JSON 当作 ABC：

```text
python -I -S -B -X utf8 L show --workspace-id WS --song-id SID --save-score-in D
```

只读取已完成会话的原生谱。回读 `score_file` 的相对路径和 SHA-256，检查 `score_check`。把 `D` 加返回的 `scores/…abc` 路径作为后续 `--score-file` 的值。已有项目导出的 ABC 也可直接核对使用。文件不同不覆盖；改谱用副本。不要在未决时新建生成批次。

## 锁定一批

先向用户说明本地引擎、操作、歌词或器乐、英文 caption、所用谱和版本数。一次生成授权对应一个请求，不因支持两版就默认加做。只给提示词或“先看看”不授权出歌。复用私人素材见[制作人素材库](producer-library.md#生成与历史)，须有对应读取和本地复用许可。不得传入整库、凭证、私人目录或无关笔记。

制作包 `PACKAGE` 与批准文件 `AUTH` 见 [主流程](../SKILL.md)：标题与项目名完全一致；人声曲用 `style` 填可直接使用的英文 caption，保留送唱语言与段落，填批准的 `lyrics_id`、`instrumental=false`，用 `--from-approved` 时不写 `lyrics` 字段。器乐曲用 `instrumental=true`、`lyrics_id=null`、`lyrics=""`，去掉 `--from-approved`。caption 加歌词最多 4096 字符，超出先讨论，不能截词。授权文件记录真实 `approval` 和 `max_generation_clicks: 1`。

独立的 `CTX` 文件示例（工作区 ID 为虚构占位）：

```json
{"platform":"ace_local","workspace_id":"abcdef123456","operation":"score_only","controls":{"batch":1,"duration":32,"max_duration":42,"bpm":90,"timesignature":4,"keyscale":"C major","seed":361214}}
```

- 工作区为实际 12 位小写十六进制 ID。`batch` 为 1 或 2，默认 1，按顺序串行合成。可选 `seed` 为 0 至 2147483646 的整数，未填会在准备时固定；两版用相邻种子。时长以秒计（1 至 600，目标不超过上限），拍号传每小节拍数 2 至 12，速度 1 至 300，调性如 `D minor`。只填已确认的限制，不把示例当作默认风格。
- `score` 必须给下方第一条命令额外加 `--score-file INPUT.abc`。使用完整 UTF-8 原生谱，包含 K: 调号及结尾小节线，不超过 64 KiB。保存标准化快照及哈希；谱头与显式控制冲突时停下核对，不改已登记文件。其他两种操作不带该参数。
- 有素材引用时，下列三条命令分别追加 `--library LIBRARY`，不能因为本机生成就跳过实时授权检查。先确认读取的是选定素材的批准版本。

```text
python -I -S -B -X utf8 P prepare-batch --project D --package-file PACKAGE --from-approved --context-file CTX --authorization-file AUTH
python -I -S -B -X utf8 P check-generation --project D --batch-id BID
python -I -S -B -X utf8 L submit --project D --batch-id BID
```

`BID` 用第一条返回的批次 ID。第二条仅作本地预检，不代表已联网。第三条仅在获准后执行一次；它再次检查输入和工作区，先持久化 `uncertain` 再提交，自动保存整批回执。不要预先手写 `record-submission uncertain` 或补填 Suno 回执。

## 核对与恢复

```text
python -I -S -B -X utf8 P status --project D
python -I -S -B -X utf8 L sync --project D --batch-id BID
```

- `review_ace_local_batch` 表示已有 `prepared` 批次，不代表已提交；先核对原批准和服务状况。`uncertain` 或 `reconcile_ace_local` 只核对原任务，不能重发、跨引擎补做或另建项目。已有回执先用无额外参数的 `sync`，它只读远端状态并在本机登记，按工作区、完整 ID、实际输入和相邻种子核验 A/B。无回执时先在既定工作区查证原操作；只有人工核实本批的全部会话后才给 `sync` 逐个追加 `--song-id SID`。不靠标题、顺序或相同种子猜认；证据不足保持未决。已经有回执的批次不能报成未提交。
- 未开始且仍为 `prepared` 时，确认取消才用主流程 `record-submission` 登记 `not_submitted`。已经 `uncertain` 的批次不能凭备注取消。仅在**用户明确确认原请求未提交且同意关闭、无回执、有独立证据**时，用 `L resolve-absent --project D --batch-id BID --evidence-file PROOF --confirm-not-submitted`。PROOF 是脱敏核实说明，不能用超时或列表为空代替证据。命令只查空闲状态和原工作区，若有可能对应的会话、信息不全或状态变化就停止。成功只终结原批次，不重发。
- `submitted` 只表示已核对身份。分别看所有 `sessions[].status`：queued、running 等待后再查；停止、失败或暂停如实报告，不自动重试。仅 `complete` 可以导出相应结果。一个版本失败不能替另一个版本改名或重新生成。

## 导出与验收

```text
python -I -S -B -X utf8 L export --project D --batch-id BID --song-id SID --formats abc
python -I -S -B -X utf8 L export --project D --batch-id BID --song-id SID --formats mp3 wav abc
```

按需选一条、逐个 SID 执行，仅出谱时只用第一条，纠音项 `score_only_no_audio` 不要求听审。原谱写入项目的 `batches/`，回看 `score_check.header`、`mismatches` 和 `missing`：回执标注的 BPM 可能与谱头不同；拍号只对照每小节拍数。报告差异，核对段落、休止与实际试听，不能把谱头当成实测音频。改谱再试唱要新批次和授权。

音频原格式导入 `audio/` 并注册候选，返回路径、哈希和候选 UUID。来源 `ace-local://sessions/…` 是本地标识，不是对外播放链接。给用户实际可听文件，不靠脚本退出码评价旋律。本地曲仅使用已获准的本机音频与实测证据，缺时间码就说明，不能把歌发往 Suno 获取分析。按[听审与归档](production-checks.md#听审)继续，不能自动选定、发信或入库。选中歌曲已登记的谱随版本进入归档，归档后补谱需要重建快照。缺嵌入身份时按原有核验要求处理，不猜造标签。
