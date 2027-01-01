# ADR-012: 知识图谱改为普通模块，模块声明所用框架

- **Status**: Accepted（取代 `ADR-011`「实现时的选择」第 1、17 条）
- **Date**: 2026-12-23
- **Scope**: `backend/core/module_registry.py`, `backend/modules/knowledge/`, `backend/modules/*/manifest.py`, `frontend/src/moduleRegistry.ts`, `tests/test_module_contract.py`

## 背景（Context）

用户明确了产品的样子：一个模块化的 AI 学习工具箱，只有模块管理和会话管理是核心，其余都是普通模块；做模块时把通用的部分抽成框架，后来的模块声明使用哪些框架即可。此前知识图谱是不能关闭的框架页，代码放在 `backend/core/`；模块用了哪些共用代码也无处可查。

## 决策（Decision）

1. **知识图谱是普通模块**（`role=target`，可关闭，默认打开），代码在 `backend/modules/knowledge/`。关闭只影响界面，卡片、映射和做到一半的运行都保留。
2. **数据和接口不变**：表名、卡片编号、`/api/knowledge/*`、设置键 `knowledge`、映射的 `source_type` / `target_type` 都照旧，因此不需要迁移。
3. **`mapping_store.py`、`material_items.py` 和建表语句留在 `core`**，因为多个模块共用。（建表语句已由 `ADR-018` 改为归各模块。）
4. **模块在 manifest 的 `uses` 里写明所用框架**。名字必须在 `FRAMEWORKS` 清单里，否则注册时报错；测试读取 import 与能力标志，漏写和多写都失败。
5. **清单只登记已经有模块在用的框架**：`jobs`、`ocr`、`publish`、`directory`。以后每抽出一个加一行。
6. **前后端登记由测试核对**：模块集合、`role`、`togglable`、目录栏必须一致。
7. **示例模块跟着测试运行**（`tests/example_module/`），《新建模块指南》只指向它，不另抄代码。

## 放弃的备选方案（Rejected Alternatives）

- **由 `uses` 决定运行时加载什么**：框架代码本来就随应用一起打包，按声明加载只增加复杂度。声明的作用是让人和测试看清依赖。
- **在旧位置留转发文件**：没有外部调用者，只会让依赖关系更难看清。
- **先为以后的框架留好接口**：材料接口、映射审核、导图等在真正抽出时再定，避免猜错。

## 后果与约束（Consequences）

- 图谱与其他业务模块互不导入；拿掉图谱，应用仍能启动。
- 教材页的映射按钮由材料接口按声明生成（`ADR-014`），不再写死目标。
- 新增模块按 `NEW_MODULE.md`；新增框架要同时更新 `FRAMEWORKS`、相关模块的 `uses` 和界面名称。
