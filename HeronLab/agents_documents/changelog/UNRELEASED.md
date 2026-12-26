# Unreleased

## [Unreleased]

### Fixed
- 修复 Tauri 打包改写主目录文件的问题：补齐 `src-tauri/Cargo.lock` 缺失的 `tauri-plugin-notification` 依赖条目、取消追踪并忽略自动生成的 `src-tauri/gen/schemas/`，并在 Windows CI 中启用 `cargo check --locked` 与干净工作区检查。
