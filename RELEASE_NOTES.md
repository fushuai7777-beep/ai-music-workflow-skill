# AI Music Workflow Skill 0.4.0 公开预览

版本：`0.4.0-skill-preview.20261214.1`。新增本地 ACE Music Flash 可选入口，保留原有 Suno 工作流。安装本 Skill 不会自动安装或启动模型。

[直接下载 Skill ZIP](https://github.com/fushuai7777-beep/ai-music-workflow-skill/releases/download/v0.4.0-skill-preview.20261214.1/ai-music-workflow-0.4.0-skill-preview.20261214.1.zip) · [校验文件](https://github.com/fushuai7777-beep/ai-music-workflow-skill/releases/download/v0.4.0-skill-preview.20261214.1/CHECKSUMS.sha256) · [本地 Flash 操作指南](https://github.com/fushuai7777-beep/ai-music-workflow-skill/blob/v0.4.0-skill-preview.20261214.1/skills/ai-music-workflow/references/ace-local.md)

## 这次可以怎么用

- **只写谱**：先生成可编辑的 ABC，核对速度、调性和每小节拍数，不合成音频。
- **按确认谱试唱**：同谱生成一版或两版，保留谱面快照，按工作区、会话和种子分辨 A、B。
- **直接作曲**：从批准的歌词与风格描述开始写谱并合成，可导出 MP3、WAV 和原生谱，进入已有听审、归档流程。
- **恢复与隐私**：超时先核对原批次，不自动重发或切换到云端。查询本地版本默认不展示歌词和风格全文，复用权限与对外提交权限分开。

## 安装与升级

下载 Assets 中的 `ai-music-workflow-0.4.0-skill-preview.20261214.1.zip` 和 `CHECKSUMS.sha256`。安装包内含 18 个文件，GitHub 的 Source code 是源码快照。**不含 ACE 引擎、权重、账号、素材库和私人作品。**

SHA-256：`f421d87debac59fce9d61c57689be20981bebf95908387f6ea2f97b8ca830615`

先备份原 Skill 和歌曲项目，再按[安装说明](https://github.com/fushuai7777-beep/ai-music-workflow-skill/blob/v0.4.0-skill-preview.20261214.1/skills/ai-music-workflow/README.md#安装与识别)替换整个 Skill 文件夹。不要让旧版写入使用了新功能的项目。在新对话中核对加载路径和版号。需要本机合成时，单独启动 [ACE Music Flash 0.1.2](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/v0.1.2/README.md)，再说：

> $ai-music-workflow 只读检查本地 ACE Flash 的版本、设备与队列状态，不要生成，不连接云端。

## 验证与限制

Windows、Python 3.12 下，针对本次安装包的 176 项隔离测试通过，含 31 项本地 Flash 测试。已在一台部署设备上用测试词实测出谱、按谱双版、直接生成和音频导出。脚本只连接本机固定回环地址，云端 ACE MCP 与 Suno 是独立路径。

谱头不等于音频实测速度，按谱试唱不保证逐音复刻、人声一致或发音准确。测试不替代用户听审、其他设备安装验证或外部交付。反馈请仅提供脱敏步骤与错误信息。
