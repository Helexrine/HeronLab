# 文字核对（`text_check`）

> 转写、识别或 AI 清洗过的文字，总有拿不准的词和 AI 改过的词。这个框架把它们列出来，让用户逐条决定，并能随时撤回。

## 什么时候用

- 文字来自语音识别、OCR 或手写识别，之后又经过模型整理。
- 不适合：整段改写或摘要（没有可以对照的原词）；审核“某条内容归到哪里”（那是映射审核）。

## 一条存疑

```text
id, from, to（可为空，表示没有建议）, reason, confident,
places: [{block, at}]       # 相对原文，按 Unicode 码点计
decision: "" | accept | keep | custom, custom
history（可选）              # 位置已丢失，只显示，不能再决定
auto（可选）                 # 程序自动采用的，不是用户采用的
no_auto（可选）              # 用户动过的自动采用；撤回后按没把握处理，重跑也不再自动采用
```

**原文不变**，显示的文字由原文加决定算出来。没决定时，有把握的显示 `to`，没把握的显示 `from`。

## 模块要提供什么

| 部分 | 做什么 |
| --- | --- |
| 声明 | manifest 的 `uses` 写 `text_check` |
| 提示词 | 固定部分接上 `text_check.GUIDE`，再写本材料特有的错误（上标丢失、听错专名等）；不要放进用户能改的那部分 |
| 建立存疑 | `new_doubt(...)`；用 `occurrences()` 找位置，最后 `drop_overlaps()` |
| 保存 | 自己读写文件，文件里存**原文**和存疑 |
| 显示 | `shown(块 id, 原文, 存疑)` 返回显示文字和标记位置 |
| 决定 | `decide()`、`decide_many()`（勾选的一起采用或撤回）、`accept_confident()`，改完保存；接口只转交参数 |
| 页面 | `TextDoubtList` 传入数据、做决定的函数和 `renderSource`（页码、时间链接等）；词里有公式等时可传 `renderText` 排版；能直接显示纯文本时再用 `MarkedText` |
| 上下文 | 返回存疑给页面前用 `text_check.in_context(doubts, {块 id: 原文})`，每条带上 `context`。只用于显示，不写进文件 |

## 什么可以自动采用

模型说有把握不够，建立存疑时 `confident` 要再过 `is_certain(旧, 新, 文字层)`：

- 只换普通单词的算有把握。
- 改到数字（含数词）、符号、单位、化学式、上下标、变量或公式的，PDF 自带的文字层也这样写才算。
- 扫描页没有可信的文字层，传空字符串。没通过的在理由里加上 `UNPROVEN`。

然后调用 `accept_certain(存疑, turned_down(上一版的存疑))`：通过的记 `accept` 加 `auto`，用户上次撤回过的留给用户。教材和视频笔记这样做；真题只用 `is_certain`，有把握的先显示、不记决定。

## 找出 AI 没说的改动

- `find_corrections()`：成稿与原文逐词比对。适合只删口头语、不拆句的清洗。
- `unstated()`：只看数字、单位和化学式。适合会拆句、补主语的提取。10⁹ 与 109 算不同，`kJ/mol`、`kJ mol-1` 与 `kJ mol -1` 算相同。
  - 原文只是空格、上下标或电荷写法不同（`HSO 4 -` 与 HSO₄⁻）不算改动；两个数字之间的空格保留。
  - 负号对不上算改动。
  - 放宽这条规则时，`tests/test_text_check.py` 里“同一事实的不同写法”和“真正的错误”两组要一起加例子。
- 教材已提取的条目按 `material_items.CHECK_RULES` 重新比对：读文件时去掉现在不会再提、用户还没决定、也没有改法的存疑，不新增。改了比对规则要把这个数加一。
- 批量“保留原样”只作用于还没决定的条目。
- 模型交回的文字已经改过时，用 `put_back()` 换回原词并算出位置，用户才能选“保留原样”。

## 看哪里的例子

- 逐词比对、旧格式转换：`backend/modules/video_notes/notes/contract.py`（`assemble`）、`upgrade.py`、`store.py`
- 只比对事实：`backend/modules/textbook/items.py`（`_doubts`、`_unreported`）
- 模型只列存疑、程序再核对一遍，Markdown 与公式里的标记：`backend/modules/past_papers/check.py`、`frontend/src/modules/past_papers/`
- 页面：`frontend/src/modules/video_notes/NotesView.tsx`、`frontend/src/modules/textbook/ItemReview.tsx`
- 文字层怎么取：`backend/modules/textbook/text_layer.py`
- 规则的测试：`tests/test_text_check.py`、`tests/test_auto_confirm.py`

## 常见的坑

- 前端取字用 `Array.from(text)`，直接按下标会被表情符号错开。
- `at` 相对原文，`marks` 相对显示文字，不要混用。
- 重叠的存疑只有先出现且更长的一条生效；建立时不去掉重叠，用户的决定会没有效果。
- 旧教材文件没有 `places`，仍逐条替换第一处（`material_items.view`）：重叠时换算成位置会改变显示的文字。
- 一个词只能有一个标记：视频里 AI 的改动落在听不清的词中间时，只留听不清那条，理由里写出转写稿原文。
- 别的模块只引用其中的函数（如图谱用 `facts()`）也算使用，`uses` 要写上。
- `facts()` 会抹平上标，只用于检查短文草稿；查识别错误要用 `unstated()`。
- `tests/fixtures/text_check_v1/` 由改动前的程序生成，不要用现在的代码重新生成。
