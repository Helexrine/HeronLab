# 记住位置（frameworks/place）

> 离开一个模块再回来，或重开程序，回到原来打开的地方。由外壳统一保存和恢复，每个模块只说记什么。

## 要提供什么

`moduleRegistry.ts` 的每一项必须写 `remembers`：字段名列表，没有位置可记的写 `"nothing"`。不写编译不过，`tests/test_module_contract.py` 也不通过；列了却没用到的字段同样不通过。页面从 `HeronModuleProps.place` 拿到只含这些字段的读写器，读写没列出的字段会直接报错。

代码在 `frontend/src/components/framework/place.ts`。

| 我想要 | 用什么 |
| --- | --- |
| 记住打开的是哪一项 | 用户选择时 `place.write("item", id)`；列表回来后 `resume(items, 当前, 跳转目标, place.read("item", ""))` |
| 按每一项分别记（章节、标签页） | `read`、`write` 的最后一个参数 `scope` 填那一项的编号 |
| 记住页签一类的选择 | `usePlaceState(place, "tab", 默认值)` |
| 记住滚动位置 | 字段写 `scroll`，调用 `useRememberedScroll(place, scope, 内容已就绪)`；同时记页面和文档框（`.md-reader-body`） |

## 规则

1. 顺序固定：从别处跳转来的目标，其次上次的位置，最后第一项。原来那项删掉了就按这个顺序往后退。
2. 只在用户选择或移动时写入。自动填的默认值不写，否则列表没加载完时会盖掉原位置。
3. 只记位置。做到一半的答题、复习中的一轮、没保存的表单是内容，不在这里恢复。
4. 改用框架之前存过的位置，用 `formerPlace(旧键)` 当默认值读一次。
5. 界面偏好（列表或卡片、分栏布局、排序）不归这里，沿用各自原有的保存方式。

## 例子

项目页：`textbook/TextbookToolPage.tsx`。子页面接着用同一个 `place`：`textbook/TextbookBrowseView.tsx`。没有目录栏的页面：`past_papers/PastPapersPage.tsx`、`sessions/SessionManagerPage.tsx`。
