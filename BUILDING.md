# 构建与开发

## 环境

- 64 位 Windows。
- 仓库随附的 `_internal/`、`recovery/PYZ.pyz` 与 `recovery/carchive/struct.marshal`。
- Windows PowerShell；重新编译启动器时需要系统的 .NET Framework 4.x C# 编译器。

旧引擎为 CPython 3.13 字节码，其他 Python 小版本不能替代随附运行环境。现有资料不能从源码重新构建全部旧业务模块；开发新功能时优先修改 `studio/`。

## 从代码启动

在项目目录打开 PowerShell：

```powershell
# 独立示例资料，适合预览界面
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\python313.ps1 -B -X utf8 run_studio.py --demo

# 正式使用，读取原应用资料
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\python313.ps1 -B -X utf8 run_studio.py
```

这里的 `ExecutionPolicy Bypass` 仅作用于该次 PowerShell 进程，不修改系统的长期设置。

`run_studio.py` 先准备启动环境，再由 `studio/runtime.py` 挂载恢复归档，最后加载业务模块。不要在挂载归档前直接导入旧业务模块；它们可能在导入时打开数据存储。开发预览请使用 `--demo`。

## 重新构建启动器

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\build_launcher.ps1
```

脚本从 `tools/Launcher.cs` 编译 x64 启动器，并嵌入 `assets/brand/zhujian.ico`。启动器加载相邻 `_internal/python313.dll`，不包含完整运行库，分发时仍须携带整个项目目录。

构建还会生成 `众妙之门-重构版.exe` 与 `清竹笺-隔离预览.exe` 两个兼容名称；公开仓库只跟踪 `竹间.exe` 和 `竹间-隔离预览.exe`。

## 更新图标

修改 `assets/brand/zhujian-source.png` 后执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\python313.ps1 -B -X utf8 tools/build_icon.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\build_launcher.ps1
```

图标工具输出 16、24、32、48、64、128、256 像素的 ICO 图层及 128 像素 PNG。原图是生成式图像工具创作的竹叶与纸笺图形。

## 代码位置

| 文件 | 职责 |
| --- | --- |
| `studio/app.py`、`theme.py`、`paper.py`、`layout.py` | 主界面、主题、纸面与布局 |
| `studio/focus.py`、`focus_session.py` | 专注计时、历史与恢复 |
| `studio/performance.py`、`performance_ui.py` | 帧间隔分析与采样界面 |
| `studio/transfer.py`、`transfer_ui.py` | HTTPS 配对、传输与界面 |
| `studio/bootstrap.py`、`runtime.py` | 启动、隔离预览、错误诊断与归档加载 |
| `tools/recover_archive.py` | 从自行保留的原 PyInstaller 成品包读取归档 |

归档恢复工具不恢复 Python 源码；公开仓库已包含启动所需归档，不需要重新运行恢复。原始旧版 EXE 不包含在公开版中。

## 数据与分发

正式版沿用 `%LOCALAPPDATA%\众妙之门`，预览在 `recovery/demo/` 或临时目录创建独立资料，启动日志保存在 `recovery/logs/` 或可用回退位置。`.gitignore` 排除这些运行数据，以及测试、内部文档和缓存。

分发副本应保留运行库、归档与资源的相对路径。第三方许可随相关组件提供，位置见 [第三方组件说明](THIRD_PARTY_NOTICES.md)。
