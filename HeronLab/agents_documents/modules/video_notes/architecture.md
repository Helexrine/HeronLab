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

## AI 整理（`notes/`）

`generate_notes()`：按段落切块 → 每块调用一次模型 → `validate()` → 不合格时带着原文和问题修复一次 → 拼接、编号、填时间 → `NotesStore.add()` 存为新版本。任何一块失败，整次不保存。

```text
<工作区>/output/
├── notes.json                 # 每个模板的版本列表和当前版本；最后写入
└── <模板>/v0001.{json,md}     # md 由 json 生成，不单独修改
```

- 每个段落必须被引用，或在 `dropped` 里注明删除原因。
- 听不清的词单独列在 `unclear`，不写进正文；`resolve()` 确认或替换后重新生成 md。
- 内置模板在 `templates.py`，规则来自用户的 `video-clean` 与 `video-musing`：
  - `lecture`（知识笔记）：每节附中文干货 `digest`，全文保留原文语言；各块完成后再调用一次模型写摘要。成稿为四段：摘要、干货、附注、全文。
  - `musing`（随想稿）：保留口吻和跑题，听不清的词由程序加 `==高光==`。字数比超出 0.7–1.0 时要求修复一次，仍超出则保存并写入 `warnings`。
- `compare.py` 对照原稿与成稿的短词串，找出丢掉或多出的整句；先要求修复，仍有的写进 `warnings`。它查不出单个词被改。
- 知识笔记要分块时，先调用一次模型统一专名写法，再交给各块；失败不影响整理。
- 模型不写时间戳和高光符号；删节、存疑与校正都以数据保存，由 `render.py` 排版。
