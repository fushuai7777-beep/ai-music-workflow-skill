# AI Music Workflow Skill

从歌词、段落设计、英文风格提示词，到本机写谱、试唱、选版、听审和归档。制作记录存放在你选择的项目目录，换对话可以接着做。

**当前版本：`0.4.0-skill-preview.20261214.1`，公开预览版。** 这是独立的歌曲创作 Skill，不是旧应用的更新包，也不包含独立的 MV 生成工具。

[直接下载 Skill ZIP](https://github.com/fushuai7777-beep/ai-music-workflow-skill/releases/download/v0.4.0-skill-preview.20261214.1/ai-music-workflow-0.4.0-skill-preview.20261214.1.zip) · [校验文件](https://github.com/fushuai7777-beep/ai-music-workflow-skill/releases/download/v0.4.0-skill-preview.20261214.1/CHECKSUMS.sha256) · [版本页](https://github.com/fushuai7777-beep/ai-music-workflow-skill/releases/tag/v0.4.0-skill-preview.20261214.1) · [安装说明](skills/ai-music-workflow/README.md#安装与识别) · [本版变化](RELEASE_NOTES.md) · [操作与输入示例](skills/ai-music-workflow/references/production-checks.md)

## 本地 ACE Music Flash

本版增加了可选的 [ACE Music Flash 用法](skills/ai-music-workflow/references/ace-local.md)。**安装包只有 Skill，不含引擎、模型或歌曲。** 写词、整理素材和使用 Suno 无需安装 Flash。

要在本地生成音乐，先[单独部署 ACE Music Flash 0.1.2](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/v0.1.2/README.md)，在运行助手脚本的同一台电脑启动服务。连接地址固定为 `127.0.0.1:23765`。先说“用 $ai-music-workflow 检查本地 ACE Flash，告诉我版本、设备和队列状态，不生成。”确认就绪且空闲后再选一种做法。

| 想做的事 | 可直接对助手说 |
| --- | --- |
| 先看旋律 | 用本地 ACE Flash 按这份歌词写一份 90 BPM 的 ABC 乐谱。核对谱头，先不合成音频。 |
| 同谱试唱 | 用我确认的 ABC 在本地唱两版，保留原谱，导出两版的 MP3 和 WAV。 |
| 一步出歌 | 用本地 ACE Flash 从头创作一版，按已确认的歌词和编曲要求生成，不上传到音乐平台。 |

ABC 是可编辑的文本乐谱，不是录音。按谱试唱不等同于音频 Cover 或音色克隆。谱头速度与请求可能不同，先核对再听。结果不明时查原批次，不自动重发或转云端。旧项目首次使用请先备份。

## 安装与升级

1. 从上述预览页的 Assets 下载 `ai-music-workflow-0.4.0-skill-preview.20261214.1.zip` 和 [CHECKSUMS.sha256](CHECKSUMS.sha256)。GitHub 自动生成的 Source code 是仓库快照，不是安装包。
2. 核对 SHA-256。Windows PowerShell 可在下载目录运行：

   ```powershell
   Get-FileHash -Algorithm SHA256 -LiteralPath '.\ai-music-workflow-0.4.0-skill-preview.20261214.1.zip'
   ```

3. 解压后核对顶层只有 `ai-music-workflow` 文件夹，内含 18 个文件。按[安装与识别](skills/ai-music-workflow/README.md#安装与识别)放入宿主的 Skill 目录。升级前先把旧版完整备份到宿主扫描范围外，不要保留两份同名安装。
4. 在新会话中调用 `$ai-music-workflow`，核对实际加载路径和版号。新建歌曲前先确定总项目目录；续作提供原单曲目录。不要将歌曲放进安装目录。

已验证的本地环境为 Windows、Python 3.12。脚本只用标准库，宿主需能发现 Skill、运行命令和读写获准的目录。仅写提示词不需要联网、建项目或配置模型密钥。

## 可以直接这样用

> $ai-music-workflow 这首歌只有歌词。先设计段落，检查容易误读的字；正式词不动，另给送唱稿和可粘贴的英文 Styles。先不生成。

> 继续原项目。请按这批的回执找出 A 版，对照两版副歌有没有重复、桥段有没有停住。标明还需要我听的地方，不替我选定稿。

> 从我已授权的私人素材库里推荐三种适合这首歌的人声或编配，说明匹配点和冲突。先不引用，也不外发。

## 工作流与边界

| 环节 | 记录与检查 |
| --- | --- |
| [歌词与批次](skills/ai-music-workflow/references/production-checks.md#双稿) | 正式歌词、送唱稿与纠音提示分别记录。按回执确认 A/B 和完整歌曲 ID，区分从头生成、只复用 Styles 和指定音源 Cover。 |
| [素材推荐](skills/ai-music-workflow/references/producer-library.md#召回与判断) | 仅检索已授权内容，给出候选及冲突；推荐不代表选用或授权第三方使用。 |
| [听审](skills/ai-music-workflow/references/production-checks.md#听审) | 有对齐证据时标记漏句、重复、停顿与发音疑点。文本回显不等于实际唱对。 |
| [定稿与交付](skills/ai-music-workflow/references/production-checks.md#归档) | 核对已选版本、所需 MP3/WAV、内嵌标识、时长与哈希。分卷需同意，交付逐封留证；归档不等于已发送。 |
| [MV 交接](skills/ai-music-workflow/references/production-checks.md#mv) | 导出核实的母带、正式歌词和时序证据。时间未确认时不制作猜测性字幕。 |

操作 Suno 时优先用宿主已连接和授权的官方 MCP，缺少能力时才由获准的浏览器或用户补足。首次生成前核实专属工作区，提交范围以本次授权为准，结果不明先查证、不重发。只有专用的 `ace_local.py` 访问本机 Flash 服务，负责本地生成与导出。脚本不登录云端账号或发送邮件。详见 [Skill 规则](skills/ai-music-workflow/SKILL.md) 和 [Suno 操作与恢复](skills/ai-music-workflow/references/suno-workflow.md)。

**旧项目**可先只读核对，不自动迁移。缺 A/B 标签时找原回执，不按 ID 排序猜测。缺交付记录不等于从未发送，不能据此补发。回退工具不能回退歌曲数据，不要用旧版写入已经使用新版功能的项目。

## 验证与反馈

在仓库根目录运行合成测试：

```text
python -B -X utf8 -m unittest discover -s tests -v
```

测试覆盖本地 Flash 接口模拟、批次中断恢复、本地记录、权限边界、版本恢复、格式检查、分卷和 MV 交接。测试结果不替代真实平台生成、人工听审、真实收件或另一台设备的安装验收。详见[预发布说明](RELEASE_NOTES.md)。

反馈请提供版号、系统与宿主、Python 版本、复现步骤和脱敏错误。不要上传密钥、Cookie、签名链接、私人歌曲、素材库、收发信息或完整项目。仓库仅提供 Skill、合成测试、公开说明与安装包校验值。此预览版未附开源许可证。
