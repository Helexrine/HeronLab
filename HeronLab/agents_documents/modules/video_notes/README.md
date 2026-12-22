# Video Notes 模块 — 小地图（README）

> **一句话定位**：把 B 站 / YouTube 链接或本地视频变成带时间戳的转写稿，后续再由 AI 整理成笔记。目前只有转写引擎，尚未注册为模块，界面中不可见。

## 核心入口文件

| 路径（`backend/modules/video_notes/transcribe/`） | 职责 |
| --- | --- |
| `source.py` | 识别链接或本地文件，生成唯一 key（含分 P / 文件指纹） |
| `fetch.py` | yt-dlp 查询信息、下载字幕或音频；ffmpeg 提取音频 |
| `asr_worker.py` | 由外部 Whisper 环境的 Python 执行，**禁止导入 HeronLab 代码** |
| `segment.py` | 字幕去重、合句、分段，段落编号 `p0001` |
| `pipeline.py` | 串联以上步骤并写入工作区目录 |
| `process.py` | 运行外部程序；取消时结束整个进程树 |
| `toolchain.py` | 定位外部运行环境并检查缺少什么 |

`files.py` 提供两部分共用的原子写入；`notes/` 是 AI 整理，见 [architecture.md](architecture.md)。

测试：`tests/test_video_transcribe.py`、`tests/test_video_notes.py`（不需要网络、显卡或外部工具）。

## 隔离边界

- 不依赖其它业务模块，也尚未接入框架。
- 运行环境（yt-dlp、ffmpeg、Whisper、模型）在外部目录，默认 `D:\Tools\video-text`，不打进安装包。
