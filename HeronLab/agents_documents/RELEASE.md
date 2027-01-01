# HeronLab 发布与打包手册（RELEASE）

> 本文件是发版、Changelog 归档、桌面打包与 GitHub Release 的唯一流程来源。日常开发收尾仍按 `MAINTENANCE.md` 执行。

## 1. 硬性约束

- 无论是否正式发版，凡涉及代码或运行时行为改动，交给人工核验前都必须打包（纯文档变更除外）。
- 当用户要求提交 GitHub 时，仅提交 `D:\Antigravity_Workspace\Heron_Lab\HeronLab` 内的改动，并自动把打包好的安装包发布到 GitHub Release。
- 未被要求时不要推送代码或创建 GitHub Release。
- 每个 GitHub Release 必须附带全装版安装包（核心 + 全部公开模块）。模块拆分完成前，第 4 节产出的安装包就是全装版。

## 2. 发版前准备

发版前先确认本地 `master` 已包含所有要发布的改动，且没有未提交的修改。

1. 确定版本号 `x.y.z`，同步以下位置（均在 `HeronLab/` 下）：
   - `pyproject.toml`
   - `backend/main.py`
   - `frontend/package.json`、`frontend/package-lock.json`
   - `src-tauri/tauri.conf.json`
   - `src-tauri/Cargo.toml`、`src-tauri/Cargo.lock`
2. 更新 `agents_documents/project_state.md` 中的“当前发布基线”。
3. 运行测试；涉及界面或打包配置时按需做构建验证。

   ```powershell
   # 首次或依赖变化后安装开发依赖（含并行运行测试用的 pytest-xdist）
   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
   # 后端测试：装了 pytest-xdist 就自动并行（最多 8 进程），加 `-n 0` 串行
   .\.venv\Scripts\python.exe -m pytest
   # 界面测试：需要先构建前端
   cd frontend; npm run build; npm run test:ui; cd ..
   ```

## 3. Changelog 归档（发版必经）

日常开发只写 `agents_documents/changelog/UNRELEASED.md`。发版前确认条目完整，在 `HeronLab/` 下执行：

```powershell
.\.venv\Scripts\python.exe .\scripts\release_changelog.py x.y.z
```

- 脚本将 `UNRELEASED.md` 归档为 `agents_documents/changelog/releases/x.y.z.md`，在 `CHANGELOG.md` 索引表顶部插入新版本行，并把 `UNRELEASED.md` 重置为空模板。
- 归档日期默认当天，可用 `--date YYYY-MM-DD` 指定。脚本拒绝覆盖已有版本、归档空日志或处理格式损坏的索引。
- 禁止手写 `releases/*.md` 或直接修改历史发布记录；归档完成后检查三个文件及索引链接。

## 4. 打包

在 `HeronLab/` 下执行：

```powershell
# 1. 构建前端
cd frontend; npm run build; cd ..

# 2. 构建 FastAPI PyInstaller Sidecar
.\.venv\Scripts\python.exe .\scripts\build_sidecar.py

# 3. 构建 Tauri 可执行文件与 NSIS 安装包
.\frontend\node_modules\.bin\tauri.cmd build
```

产物：
- 安装包：`src-tauri/target/release/bundle/nsis/HeronLab_x.y.z_x64-setup.exe`
- 便携版：`src-tauri/target/release/heronlab.exe`（需与 `heron-backend.exe` 放在一起）

### 试用单独安装的模块

> 模块包还没有签名（`ADR-009`），只供自己试用：不要发布 `.heronmod`，也不要发布下面这种缺模块的安装包。

```powershell
# 打模块包：build/modules/<id>-<版本>.heronmod
.\.venv\Scripts\python.exe .\scripts\build_module.py video_notes

# 打不含该模块的应用：设好变量后照上面三步构建，完成后清掉变量
$env:HERON_EXTERNAL_MODULES = "video_notes"
Remove-Item Env:HERON_EXTERNAL_MODULES

# 关掉 HeronLab 后安装、卸载、查看；重新打开后生效，卸载不删除数据
.\src-tauri\target\release\heron-backend.exe module install .\build\modules\video_notes-0.1.0.heronmod
.\src-tauri\target\release\heron-backend.exe module remove video_notes
.\src-tauri\target\release\heron-backend.exe module list
```

## 5. 提交 GitHub 与 GitHub Release

仅当用户明确要求提交 GitHub 或发布时执行：

```powershell
cd D:\Antigravity_Workspace\Heron_Lab
git status
git add HeronLab/<path>   # 仅逐个暂存 HeronLab 内的本次发布文件，排除 UserGuide/Archived/_acl_recovery 等
git diff --cached --name-only
git commit -m "chore(release): vx.y.z"
git push origin master
```

发布 Release（使用 GitHub CLI）：

```powershell
gh release create vx.y.z "HeronLab\src-tauri\target\release\bundle\nsis\HeronLab_x.y.z_x64-setup.exe" `
  --repo Helexrine/HeronLab `
  --title "HeronLab vx.y.z" `
  --notes-file "HeronLab\agents_documents\changelog\releases\x.y.z.md"
```

- 标签沿用 `vX.Y.Z`；Release 说明直接使用 `changelog/releases/X.Y.Z.md`。
- 推送 `v*` 标签后，`.github/workflows/release-windows.yml` 会在 `windows-latest` 上自动构建 PyInstaller sidecar、前端与 Tauri NSIS 安装包，并创建或更新对应的 GitHub Release（含预发布标记）。
- 若本机没有 `gh`，在 GitHub 网页按同一版本号创建 Release 并手动上传安装包；不要省略安装包。
- 远端：`https://github.com/Helexrine/HeronLab.git`。

## 6. 发版验收清单

- [ ] 版本号已在所有声明与锁文件中同步。
- [ ] `UNRELEASED.md` 已通过脚本归档，索引含新版本链接，活动日志已重置。
- [ ] 测试通过，安装包与便携版已生成且文件名匹配新版本。
- [ ] 提交只包含 `HeronLab` 范围内的发布改动。
- [ ] （仅 GitHub 发布时）`vX.Y.Z` Release 已创建并附带安装包。
