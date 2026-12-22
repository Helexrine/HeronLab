# Video Notes 模块 — 小地图（README）

> **一句话定位**：把 B 站 / YouTube 链接或本地视频变成带时间戳的转写稿，再由 AI 整理成笔记，并让用户核对 AI 改过和没把握的词。

## 核心入口文件

| 路径（`backend/modules/video_notes/transcribe/`） | 职责 |
| --- | --- |
| `source.py` | 识别链接或本地文件，生成唯一 key（含分 P / 文件指纹） |
| `fetch.py` | yt-dlp 查询信息、下载字幕或音频；ffmpeg 提取音频 |
| `asr_worker.py` | 由外部 Whisper 环境的 Python 执行，**禁止导入 HeronLab 代码** |
| `segment.py` | 字幕去重、合句、分段，段落编号 `p0001` |
| `pipeline.py` | 串联以上步骤并写入工作区目录 |
| `process.py` | 运行外部程序；取消时结束整个进程树 |
| `toolchain.py` | 在框架的 `backend/core/speech.py` 之上补充 yt-dlp、cookies 与分段参数，并检查缺少什么 |

`notes/` 是 AI 整理，见 [architecture.md](architecture.md)。接入框架的部分：

| 路径 | 职责 |
| --- | --- |
| `manifest.py` / `router.py` | 模块契约；`/api/modules/video_notes` 路由 |
| `service.py` | 每个视频一个工作区；转写与整理任务 |
| `settings.py` | 默认模型、可编辑的整理要求（语音识别属于框架设置） |
| `frontend/src/modules/video_notes/` | 页面、运行弹窗、核对栏、设置；`messages.ts` 把后端英文信息换成界面文字 |

测试：`tests/test_video_transcribe.py`、`tests/test_video_notes.py`、`tests/test_video_notes_module.py`、`frontend/ui-tests/video-notes.test.mjs`（不需要网络、显卡、外部工具或真实模型）。

## 隔离边界

- 不依赖其它业务模块。
- 整理笔记通过 `backend/core/text_models.py`，可用模型池里的 API 模型或本机 Claude Code（无工具、不保存会话）。
- 本地视频的声音只有在用户本次勾选允许后，才会发给在线语音服务（`allow_upload`）。
- 运行环境（yt-dlp、ffmpeg、Whisper、模型）在外部目录，默认 `D:\Tools\video-text`，不打进安装包；语音识别的方式、模型与位置在「设置 → 模型 → 语音识别」修改，页面与运行弹窗可直接跳转。
