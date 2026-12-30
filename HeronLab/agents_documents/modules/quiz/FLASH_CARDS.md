# 抽卡玩法：卡片字段与问题卡导出格式

## 导入文件（`QuizImportPayload` v1）里用到的字段

| 位置 | 字段 | 说明 |
| --- | --- | --- |
| `deck.meta` | `default_play_mode: "flash"` | 打开卡组默认抽卡 |
| `items[]` | `asset_ref` | 正面图；文件名不要带答案 |
| `items[]` | `prompt` / `answer_canonical` / `aliases` / `section_title` | 正面文字（不能泄露答案）/ 名称 / 别名（含中文名）/ 章节 |
| `items[].payload.source` | `book`、`pdf_page`、`book_page`、`parts[]{pdf_page, book_page, clip_pt}`、`masks[]{text, px}` | 出处与裁图坐标；背面显示 `book_page` |
| `items[].payload.flash_flag` | `{reasons[], note}` | 导入时直接标记，不存入题目 |
| `cards[].structured.images[]` | `{ref, kind}`，`kind` 为 `general \| mechanism \| other` | 背面图，可多张；同一张小卡供多道题共用；只能是包内或 `shared:` 图片 |

`reasons` 取值：`name_visible`（露出人名）、`mechanism`（含机理）、`bad_crop`（图裁错）、`wrong_reaction`（配错反应）、`other`。

## 导出文件夹

`<卡组目录>/exports/flagged-<UTC 时间>/`：`manifest.json` 加每张卡一个子目录（`front.*`、`back-N.*`）。

`manifest.json`：`format`（`heron-quiz-flagged/1`）、`deck_id`、`deck_title`、`exported_at`、`deck_cards[]{card_id, name}`、`items[]`。
`items[]`：`item_id`、`reasons`、`note`、`answer_canonical`、`aliases`、`section_title`、`card_id`、`front_image`、`back_images[]{file, kind}`、`source`、`fixed`、`original`（导出时的值与图片 SHA-256，不要改）。

## 修复后导回

在原文件夹里改图片或 `manifest.json`，再在「有问题的卡」里点「导回修复」。

- 可改：`answer_canonical`、`aliases`、`section_title`、`card_id`（换成 `deck_cards` 里另一张，用于配错反应）、正面图、`back_images`（可增删，新图放进同一文件夹）。
- 有任何改动，或 `fixed: true`，该卡才会更新并取消标记；其余保持标记。
- 题目编号不变，抽卡记录与复习排期保留。新图按内容另起文件名，旧图保留。改背面图会影响共用这张小卡的本组题目；别的卡组也在用时先复制一份。
- 写入前自动做一次卡组备份（`pre_flag_fix`）。图片只收 PNG、JPEG、WebP。
