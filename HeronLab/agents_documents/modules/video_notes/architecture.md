# Video Notes 模块架构

## 数据流

`parse_source()` → `resolve_video()`（得到 `VideoInfo.key`，用于命名工作区）→ `transcribe()`：有字幕用字幕，否则取音频跑 Whisper → 分段 → 落盘。

```text
<工作区>/
├── raw/meta.json                     # 视频信息
├── raw/subtitle.srt 或 whisper.json  # 原始文字
├── parsed/transcript.md              # 供阅读
└── parsed/transcript.json            # 供程序使用；最后写入，存在即表示转写完整
```

## 关键约定

1. **key 必须区分每一个分 P 和每一个本地文件**：`bilibili-<BV>-p<N>`、`youtube-<id>`、`local-<指纹>`。旧工作流只按 BV 号缓存，会让 P2 复用 P1 的文字。
2. **时间戳只来自程序**：AI 整理时只引用段落编号，不让模型写时间。
3. **失败、取消或强制重跑不影响已有转写稿**：中间文件放 `.transcribe_tmp/`，结束即删除；本地视频只读原文件，不复制。
4. **同一时间只跑一个 Whisper**：进程内锁。框架有了显卡任务队列后改用框架的。
5. **登录 cookies**：只检查文件是否存在，把路径交给 yt-dlp；不读取内容，不写日志。
6. **打包**：`asr_worker.py` 必须以真实文件存在，由 `scripts/build_sidecar.py` 的 `--add-data` 带入。
