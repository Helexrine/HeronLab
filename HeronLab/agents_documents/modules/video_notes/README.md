# 视频笔记（`modules/video_notes`）

> 把 B 站 / YouTube 链接或本地视频变成带时间戳的转写稿，再由 AI 整理成笔记，并让用户核对 AI 改过和没把握的词。

**现状**：转写、AI 整理（知识笔记、随想稿）、模块注册与页面已实现，待桌面版验收。

## 从哪里看代码

| 要改什么 | 从这里开始（`backend/modules/video_notes/`） |
| --- | --- |
| 模块声明、接口 | `manifest.py`、`router.py`；单独安装用的 `module.json`（`ADR-009`） |
| 工作区、转写与整理任务 | `service.py` |
| 默认模型、可编辑的整理要求 | `settings.py`（语音识别是框架设置，见 `backend/core/speech.py`） |
| 识别链接、下载、分段 | `transcribe/source.py`、`fetch.py`、`segment.py`，由 `pipeline.py` 串联 |
| Whisper 执行 | `transcribe/asr_worker.py`（由外部环境的 Python 运行，**禁止导入 HeronLab 代码**） |
| AI 整理流程与校验 | `notes/runner.py`、`contract.py`、`templates.py` |
| 丢句检查 | `notes/compare.py` |
| 核对规则、改字检查 | `backend/core/text_check.py`（`frameworks/text_check.md`） |
| 排版、版本存储、旧格式转换 | `notes/render.py`、`store.py`、`upgrade.py` |
| 页面 | `frontend/src/modules/video_notes/`；`messages.ts` 把后端英文信息换成界面文字 |
| 测试 | `tests/test_video_*.py`、`frontend/ui-tests/video-notes.test.mjs`（不需要网络、显卡或真实模型） |

## 数据流

`parse_source()` → `resolve_video()`（得到 `VideoInfo.key`，用于命名工作区）→ `transcribe()`：有字幕用字幕，否则取音频跑 Whisper → 分段 → 落盘。

```text
<工作区>/
├── raw/meta.json                     # 视频信息
├── raw/subtitle.srt、whisper.json 或 asr.json  # 原始文字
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
- 版本文件里段落存原文，存疑都在 `doubts`：听不清的词为没把握，AI 改过的词若只是普通单词，自动采用（`auto`）；改到数字、符号、单位的为没把握，先显示原词。`NotesStore.decide()` 记下决定并重新生成 md，随时可撤回；只影响全文，不改摘要与干货。
- 旧版本文件（schema 1）由 `upgrade.py` 在读取时转换，第一次改动才写回并留 `vNNNN.v1.json`；找不回位置的只作历史显示。
- 内置模板在 `templates.py`，规则来自用户的 `video-clean` 与 `video-musing`：
  - `lecture`（知识笔记）：每节附中文干货 `digest`，全文保留原文语言；各块完成后再调用一次模型写摘要。成稿为四段：摘要、干货、附注、全文。
  - `musing`（随想稿）：保留口吻和跑题，听不清的词由程序加 `==高光==`。字数比超出 0.7–1.0 时要求修复一次，仍超出则保存并写入 `warnings`。
- `compare.py` 对照原稿与成稿的短词串，找出丢掉或多出的整句；先要求修复，仍有的写进 `warnings`。单个词的改动由 `text_check.find_corrections()` 查。
- 知识笔记要分块时，先调用一次模型统一专名写法，再交给各块；失败不影响整理。
- **上下文能确定的错字直接改正**，写进模型回答的 `corrections`；没把握才保留原词并写进 `unclear`。程序不只信模型的列表，还对照原稿补上漏报的短改动。
- 模型不写时间戳和高光符号；删节、存疑与校正都以数据保存，由 `render.py` 排版。

## 工作区、任务与路由

- 工作区存在 `workspaces` 表，目录名是视频 key；按 `meta.video.key` 查重，再次添加同一视频会打开已有的工作区。改标题不改目录名。
- `POST /workspaces/{id}/run`：已有转写稿则直接整理，否则先转写；`template` 为空时只转写。同一视频同时只有一个任务，运行中不能归档。
- 默认模型：公开链接用设置里的模型或模型池第一个；本地视频只会自动选用本机或内网地址的模型，没有就要求用户选择，不会自动发到线上。
- `places[].at` 与 `marks` 都按 Unicode 码点计数，前端用 `Array.from()` 取字。
- 时间链接用 `target="_blank"`，桌面版依赖 `shell:allow-open` 权限交给系统浏览器。

## 隔离边界

- 不依赖其它业务模块。
- 整理笔记通过 `backend/core/text_models.py`，可用模型池里的 API 模型或本机 Claude Code（无工具、不保存会话）。
- 本地视频的声音只有在用户本次勾选允许后，才会发给在线语音服务（`allow_upload`）。
- 运行环境（yt-dlp、ffmpeg、Whisper、模型）在外部目录，默认 `D:\Tools\video-text`，不打进安装包；语音识别的方式、模型与位置在「设置 → 模型 → 语音识别」修改，页面与运行弹窗可直接跳转。

## 已知坑点

- Whisper 在显存不足时退回 CPU，会慢很多；结果的 `device` 与 `warnings` 会注明。
- B 站把弹幕列为字幕轨道（`danmaku`），YouTube 自动字幕含机器翻译；`pick_subtitle()` 已排除或降级。
- 外语歌曲会被 Whisper 误判语言并编造文字，且没有警告（实测保加利亚语歌曲被识别成英语）；这类内容应手动指定语言。
- 丢句检查查不出短句，英文里夹着常见词组的句子也可能漏报。
- 程序补充的改动里会混入少量正常润色（例如合并口吃时换的词）；宁可多列，不漏掉改字。

## 验证情况

- **已用真实 ffmpeg / yt-dlp 验证**：本地 HTTP 视频的查询、音频下载与转换。
- **已在用户的 Windows 电脑上实测（匿名访问）**：YouTube 人工字幕与 Whisper（CUDA）、B 站分 P、中文文件名的本地视频、复用、加载模型时取消。
- **未验证**：B 站自带字幕、YouTube 自动字幕、需要登录的视频、长视频、真人讲课、下载或正式转写途中取消、显卡失败后真实退回 CPU、打包版（含时间链接能否打开系统浏览器）。
- **提示词**：用 deepseek-flash 试跑过两轮；此后放宽了改字规则，新规则未用真实模型跑过；本地模型未试。

## Pending

- [ ] 用新规则和本地模型各试跑一次。
- [ ] Obsidian 发布（先解决重新发布会覆盖手工修改）。
- [ ] Agent 工具。
