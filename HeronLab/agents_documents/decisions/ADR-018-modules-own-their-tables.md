# ADR-018: 模块自己声明数据表

- **Status**: Accepted（取代 `ADR-012` 第 3 条中“建表语句留在 `core`”的部分）
- **Date**: 2027-01-01
- **Scope**: `backend/core/{module_registry,db,workspace_rows,mapping_store}.py`, `backend/core/db_parts/`, `backend/modules/*/{tables,store}.py`

## 背景（Context）

用户决定把模块做成可以单独安装、单独开发（方案编号 `ADR-009`，加载器动工时写入）。此前所有模块的建表语句、升级步骤和考纲的读写函数都在 `backend/core/`，改一个模块的表就要改框架；教材恢复时还直接读写考纲的表，拿掉考纲就会出错。

## 决策（Decision）

1. **表归模块**。模块在 `tables.py` 写建表语句和升级步骤，在 manifest 的 `tables`（`ModuleTables`）声明。打开数据库时，框架先建自己的表，再按注册表逐个执行。
2. **只有模块自己能在 SQL 里写自己的表名**。框架需要处理的两种情况由声明给出：`folder_items`（侧边栏条目所在的表）、`per_workspace`（随 `workspaces` 的一行删除和恢复的表）。
3. **留在框架的表**：设置、模型、工作区、文件夹、会话、发布记录、`knowledge_mappings`、`review_schedule`、`review_log`。
4. **表名、列和数据都不变**，旧库不需要迁移。
5. **映射目标的名称由目标模块提供**（`MappingTarget.describe_scopes`），映射层不再查考纲的表。

## 放弃的备选方案（Rejected Alternatives）

- **每个模块一个数据库文件**：映射、复习和删除需要在同一事务里改模块和框架的表，分开后做不到。
- **现在就记录各模块的数据版本**：目前的升级都是补列，可以重复执行；版本号等模块能单独升级时再加。

## 后果与约束（Consequences）

- 没装的模块不建表；它以前的表和数据原样留在库里，装回来继续用。
- `tests/test_module_contract.py` 检查：每张表只有一个主人、别处的 SQL 不写模块的表名、拿掉任一模块后框架对表的操作仍可用。
