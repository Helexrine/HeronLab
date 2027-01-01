# ADR-009: 核心与业务模块分开打包，启动时加载本地安装的模块

- **Status**: Accepted
- **Date**: 2027-01-01
- **Scope**: `backend/core/{installed_modules,module_registry}.py`, `frontend/src/{installedModules,moduleHost,moduleRegistry}.ts`, `frontend/src/modules/*/module.tsx`, `scripts/build_{sidecar,module}.py`

## 背景（Context）

所有模块编进同一个安装包：想少装一个不行，只改一个模块也要整包重发。`ADR-012`、`ADR-018`、`ADR-019` 之后，模块已经可以整个拿掉。本条取代 `ADR-005` 中“永久排除运行时动态加载”这一项。

## 决策（Decision）

1. **范围**：核心可以在启动时加载用户从本地文件导入、并由项目私钥签名的模块。模块与应用权限相同，没有沙箱。第三方模块原则上允许，待安全设计完成后另立决定开放。私用模块不进入公开仓库和公开安装包。
2. **继续排除**：应用自行从网络下载并安装模块、由 Agent 安装模块、远程安装 MCP。
3. **包**：`.heronmod` 是 zip，含 `module.json`（id、中英文名、版本、`host_api`）、`backend/<id>/`、`ui/module.{js,css}`。装在指针目录的 `modules/<id>/`，与数据目录分开，重启后生效。
4. **加载**：后端把包目录接到 `backend.modules` 的搜索路径，导入路径与内置时相同。前端页面是一个 ES 模块，React 和框架组件从 `moduleHost.ts` 取，与应用共用一份。
5. **出错隔离**：装来的模块在导入、建表、挂接口或载入页面时出错，就不用它，应用照常启动，原因显示在模块管理页。内置模块出错仍直接报错。
6. **同名时内置优先**：装来的那份不加载，显示为“没有使用”。
7. **卸载不删除用户数据**，重装后数据仍在。

## 放弃的备选方案（Rejected Alternatives）

- **每个模块一个进程**：模块直接用 `backend.core` 的任务、数据库和设置，分进程要把它们全改成远程接口。
- **安装时重新打包**：用户电脑上没有构建工具。

## 后果与约束（Consequences）

- **目前还没有签名校验**，只能用命令行安装自己打的包。签名和导入界面完成前，不对外发布 `.heronmod`，也不发布缺模块的安装包。
- 删改 `backend.core`、`ModuleManifest` 或 `moduleHost.ts` 里模块用得到的东西，会弄坏已装的模块：把 `HOST_API` 加一。
- 模块要用的第三方库必须随核心打包；`build_sidecar.py` 会按全部模块的导入自动带上。模块新用了一个库，就要发新的核心。
- 核心不得依赖某个模块带来的文件或样式。
- 还没做：升级前备份与回滚、连续启动失败时自动停用、模块数据的版本号。
