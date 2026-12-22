# Video Notes 模块状态

- **现状**：转写引擎已实现，未接入框架与界面。
- **已用真实 ffmpeg / yt-dlp 验证**：本地 HTTP 视频的查询、音频下载与转换。
- **未验证**：真实 B 站 / YouTube 链接、真实 Whisper 与显卡、Windows 上的打包版。

## 已知坑点

- Whisper 在显存不足时退回 CPU，会慢很多；结果的 `device` 与 `warnings` 会注明。
- B 站把弹幕列为字幕轨道（`danmaku`），YouTube 自动字幕含机器翻译；`pick_subtitle()` 已排除或降级。

## 后续

模块注册、归档与任务队列 → 页面 → AI 整理模板 → Obsidian 发布与 Agent 工具。
