# 抽卡玩法：卡片字段与问题卡导出格式

## 导入文件（`QuizImportPayload` v1）里用到的字段

| 位置 | 字段 | 说明 |
| --- | --- | --- |
| `deck.meta` | `default_play_mode: "flash"` | 打开卡组默认抽卡 |
| `deck.meta` | `play_modes: ["flash"]` | 卡组只用列出的玩法（卡组设置里可改）；空列表或认不出的名字＝不限。只含抽卡时不提供「加入复习」和小卡抽屉，已有排期保留 |
| `items[]` | `asset_ref` | 正面图；文件名不要带答案 |
| `items[]` | `prompt` / `answer_canonical` / `aliases` / `section_title` | 正面文字（不能泄露答案）/ 名称 / 别名（含中文名）/ 章节 |
| `items[].payload.source` | `book`、`pdf_page`、`book_page`、`parts[]{pdf_page, book_page, clip_pt}`、`masks[]{text, px}` | 出处与裁图坐标；背面显示 `book_page` |
| `items[].payload.explanation` | 字符串 | 本实例说明，背面纯文本显示、保留换行 |
| `items[].payload.explanation_images` | 图片引用列表 | 本实例说明的原页面裁图，背面依次显示；引用必须在包内（或已有的 `shared:` 图片） |
| `items[].payload.flash_flag` | `{reasons[], note}` | 导入时直接标记，不存入题目 |
| `cards[].structured.images[]` | `{ref, kind}`，`kind` 为 `general \| mechanism \| overview \| other`（`overview` 折叠在「重点」里） | 背面图，可多张；同一张小卡供多道题共用；只能是包内或 `shared:` 图片 |
| `cards[].body_md` | 字符串 | 机理文字，背面纯文本显示、保留换行 |
| `cards[].structured.overview` | 字符串 | 背面末尾默认折叠的「重点」/「Importance」 |

背面顺序：名称、别名、章节与页码 → `explanation`、`explanation_images` → `body_md` → 背面图 → 折叠的 `overview` 与 `overview` 图。这些字段都没有的卡保持原来的顺序（背面图在 `body_md` 之前）。一本书的中、英文版各做一个卡组，卡内文字不做语言切换。

`reasons` 取值：`name_visible`（露出人名）、`mechanism`（含机理）、`bad_crop`（图裁错）、`wrong_reaction`（配错反应）、`other`。

## 大卡组用 zip 导入

「卡组文件」也接受 `.zip`：里面恰好一个 `.json`（同上格式，不写 `assets`），旁边 `assets/` 下放图片（PNG、JPEG、WebP），引用路径与 JSON 里一致。可以整体套一层文件夹。直接入库，不经草案页；重名时可选「导入为新卡组」。上限：压缩包 300 MB、解开 400 MB、单张 10 MB。实现在 `importers/zip_package.py`。

整本书约 1800 张图，内嵌 JSON 约 90 MB，超过按路径读取的 10 MB 上限，用 zip。

## 导出文件夹

`<卡组目录>/exports/flagged-<UTC 时间>/`：`manifest.json` 加每张卡一个子目录（`front.*`、`back-N.*`）。

`manifest.json`：`format`（`heron-quiz-flagged/1`）、`deck_id`、`deck_title`、`exported_at`、`deck_cards[]{card_id, name}`、`items[]`。
`items[]`：`item_id`、`reasons`、`note`、`answer_canonical`、`aliases`、`section_title`、`card_id`、`front_image`、`back_images[]{file, kind}`、`source`、`fixed`、`original`（导出时的值与图片 SHA-256，不要改）。

## 修复后导回

在原文件夹里改图片或 `manifest.json`，再在「有问题的卡」里点「导回修复」。

- 可改：`answer_canonical`、`aliases`、`section_title`、`card_id`（换成 `deck_cards` 里另一张，用于配错反应）、正面图、`back_images`（可增删，新图放进同一文件夹）。
- 有任何改动，或 `fixed: true`，该卡才会更新并取消标记；其余保持标记。
- `explanation_images` 不随问题卡导出，导回修复时原样保留。
- 题目编号不变，抽卡记录与复习排期保留。新图按内容另起文件名，旧图保留。改背面图会影响共用这张小卡的本组题目；别的卡组也在用时先复制一份。
- 写入前自动做一次卡组备份（`pre_flag_fix`）。图片只收 PNG、JPEG、WebP。

## 作答

正面输入框回车即比对名称与别名（沿用作答检查，含拼写容错）并翻面，按结果预选自评，再回车确认；空着回车或按空格只翻面。

## 按人名反应判答案

`deck.meta.name_answers: true`（卡组设置「按人名反应判答案」），实现与规则表在 `name_match.py`、`tests/test_quiz_name_match.py`：

- 忽略大小写、重音、撇号与所有格、连字符/破折号/空格，人名顺序不限；几个人名写任意几个都算。
- 类型词（中英文）可省略或只写 reaction/反应；写成另一种类型判错。
- 省略后也能指卡组里另一个反应时不判分、不翻面，提示写完整；整名或别名完全匹配一律算对。
- 拼写容错只给够长的词（拉丁 5、中文 4 个字符，差 1），不让两个反应互相算对。

选章节是单列勾选列表：按书中顺序，行末为该章卡数，支持搜索、全选、清空、Shift 连选与框选。

