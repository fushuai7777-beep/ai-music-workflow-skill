# AI Music Workflow Skill 0.3.0 公开预览

版本：`0.3.0-skill-preview.20261214.1`。本版重点解决选错版本、纠音字混入正式歌词，以及归档后难以确认交付进度的问题。仍为预发布，不是稳定版。

## 本版变化

- **版本和生成记录**：按实际回执保存 A/B 对应关系、歌曲 ID 与制作上下文。支持记录工作区、操作类型、参考源、声音与参数，区分未设置和数值 0。结果不明时先核对。
- **歌词与听审**：正式歌词、送唱稿和逐行纠音记录分开保存。可用授权取得的时序与文字证据比较两个版本，标记疑似漏词、重复和停顿。发音是否正确仍靠实际听审。
- **制作人素材库**：按本曲人声、曲风、律动、配器等条件检索，列出匹配项和冲突。推荐、引用及向第三方提交是不同的授权。
- **定稿与交付**：核对实际选中的 MP3、WAV 和歌曲身份。支持分卷预览、跨会话恢复与逐封回执，区分已归档、已发送、附件已回读和收件确认。脚本不直接发送邮件。
- **MV 交接**：导出核实的定稿母带、两份歌词和时间证据。只在时序经过确认时用正式词生成字幕，不包含 MV 生成工具。

## 安装与升级

下载 Assets 里的 `ai-music-workflow-0.3.0-skill-preview.20261214.1.zip` 及 `CHECKSUMS.sha256`。安装包包含 16 个文件，GitHub 的 Source code 不是安装包。

SHA-256：`8ee7d22018889fb304e622685febb521bc1363e4b7219c13d12520d3ddff2648`

先备份旧版，按[安装说明](https://github.com/fushuai7777-beep/ai-music-workflow-skill/blob/v0.3.0-skill-preview.20261214.1/skills/ai-music-workflow/README.md#安装与识别)整目录替换。新会话核实加载位置与版本。旧项目先只读检查，不自动迁移或补发。旧回执证据不足时不推断 A/B。回退只恢复工具，不恢复项目数据。

[版本、听审与交接用法](https://github.com/fushuai7777-beep/ai-music-workflow-skill/blob/v0.3.0-skill-preview.20261214.1/skills/ai-music-workflow/references/production-checks.md) · [素材推荐用法](https://github.com/fushuai7777-beep/ai-music-workflow-skill/blob/v0.3.0-skill-preview.20261214.1/skills/ai-music-workflow/references/producer-library.md#召回与判断)

## 验证与限制

在 Windows、Python 3.12 下，安装包隔离测试 145 项通过。脚本仅使用标准库，不包含私人歌曲、素材库、账号或本地配置。平台操作依赖宿主连接与本次授权。

未把离线测试当作真实平台生成、下载、听审或收件验收。另一台干净电脑的本版安装与新会话自动发现仍待验证。反馈请仅提供脱敏步骤与错误信息。未新增许可证。
