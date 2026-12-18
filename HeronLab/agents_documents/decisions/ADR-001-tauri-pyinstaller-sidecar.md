# ADR-001: 采用 Tauri v2 + PyInstaller FastAPI Sidecar 与动态端口

- **Status**: Accepted
- **Date**: 2026-12-18（回填自既有架构）
- **Scope**: `src-tauri/src/lib.rs`, `backend/sidecar_entry.py`, `backend/core/config.py`, `scripts/build_sidecar.py`

## 背景（Context）

HeronLab 需要本地桌面端体验（Windows 10/11）、原生文件系统/字体能力，同时后端重度依赖 Python 生态（FastAPI、PyMuPDF、OpenAI SDK、OCR/MinerU 适配）。最终用户不应被要求手动安装 Python 环境。

## 决策（Decision）

1. 使用 **Tauri v2（Rust + WebView2）** 作为轻量桌面壳。
2. 通过 `scripts/build_sidecar.py` 用 **PyInstaller** 将 FastAPI 后端打包为独立二进制 `heron-backend.exe`（Sidecar），由 Tauri 在启动时拉起并在退出时清理。
3. 生产态由 Rust 调用 `find_free_port()` 绑定随机空闲端口，并通过 Tauri Command `get_backend_url` 注入前端，避免固定端口冲突；开发态继续直连 `127.0.0.1:8787`。
4. 母数据目录位置通过与可执行文件同级的 `data_root_pointer.json` 持久化，支持用户一键迁移数据目录。

## 放弃的备选方案（Rejected Alternatives）

- **Electron + 内嵌 Python**：安装包与内存占用过大，且仍需维护 Python 运行时分发。
- **全 Rust 重写后端**：放弃 Python PDF/LLM/OCR 生态，研发效率过低。
- **固定端口 8787 启动 Sidecar**：多开实例或与其他本地服务冲突时会导致启动失败。

## 后果与约束（Consequences）

- 安装包体积精简，用户开箱即用，无需配置 Python。
- **必须遵守**：`backend/core/config.py` 中所有相对路径必须兼容 `sys.frozen`（PyInstaller 冻结态）与源码运行态；改动后端依赖或入口后，发版必须重新执行 `build_sidecar.py` 再 `tauri build`。
