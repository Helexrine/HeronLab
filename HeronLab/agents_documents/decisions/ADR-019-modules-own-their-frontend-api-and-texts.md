# ADR-019: 模块自己带前端接口和界面文字

- **Status**: Accepted
- **Date**: 2027-01-01
- **Scope**: `frontend/src/{api,moduleRegistry}.ts`, `frontend/src/i18n/`, `frontend/src/api/`, `frontend/src/modules/*/{api,locale}.ts`

## 背景（Context）

`ADR-018` 让数据表归了模块，前端仍有两处所有模块共写：`api/<模块>.ts` 汇总成一个 `api` 对象，`i18n/locales/<模块>.ts` 汇总成一份词典。考纲页用着教材的文字，框架组件用着知识图谱和教材的文字与类型，拿掉一个模块，别处就编译不过。

## 决策（Decision）

1. **请求和类型归模块**：写在 `modules/<id>/api.ts`，导出 `<模块>Api`。`frontend/src/api.ts` 只汇总框架的接口，也是模块取得 `req`、`jsonBody`、`hostBridge` 的入口。
2. **界面文字归模块**：写在 `modules/<id>/locale.ts`，包括 `tab.<id>`。`HERON_TABS` 用 `texts` 登记，`registerTexts` 在界面显示前把它们并入词典；`ModuleTexts` 的类型合并让 `t()` 仍能在编译时查出写错的键。
3. **几个模块共用的归框架**：材料接口（`api/materials.ts`）、映射审核的类型（`api/mapping.ts`）、`ReviewState`，以及侧挂页图、任务横幅、覆盖进度、侧边栏的文字。只是碰巧同文的，各模块各写一份。

## 放弃的备选方案（Rejected Alternatives）

- **每个模块一个独立的翻译函数**：几百处 `t()` 都要改，框架也显示不了模块的标签名。

## 后果与约束（Consequences）

- 拿掉任一业务模块的文件夹和它在 `moduleRegistry.ts` 的登记后，其余前端代码仍能通过类型检查。
- `tests/test_module_contract.py` 检查只有注册表能导入模块；`tests/test_i18n_keys.py` 检查文字已登记、别处不用模块的文字。
- 模块图标仍写在 `App.tsx`，登记仍集中在 `moduleRegistry.ts`，等加载器（`ADR-009`）动工时处理。
