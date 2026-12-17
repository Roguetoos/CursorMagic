# CursorBox V1.0

自用的 Windows 11 鼠标指针工具箱：**真实像素放大 / 缩小**、**指针主题包管理**、**全局快捷键一键隐藏指针**。  
单进程 · 免管理员 · 空闲零轮询 · 比安奇绿极简界面。

![界面截图](docs/screenshot.png)

## 功能

- **自定义指针大小（32–256 px，16 px 一档）**
  - 不再只改注册表 `CursorBaseSize`：主题内嵌原生档位直接无损取图，其余档位用高清原生帧 LANCZOS 重采样，重建只含目标像素的 `.ani` / `.cur`（保留帧数、帧率、热点与动画序列）。
  - 应用时按目标像素通过 `LoadImage + SetSystemCursor` 换入 17 类系统光标，并把方案 / 尺寸同步到注册表；CursorBox 启动时会按保存尺寸再次换入原生位图（锁屏 / 切换用户后系统若重新加载了指针也能恢复）。应用后状态栏会标注「原生高清 / 高清重采样 / 低清源放大」。
- **指针主题管理**
  - 导入主题压缩包（zip）：只读解析，`Install.inf` 只当文本读取，绝不执行；解包缓存在 `%LOCALAPPDATA%\CursorBox\themes`。
  - 列表预览（按主题帧率播放动画）、一键「应用所选」、删除主题库副本（不动原始文件）。
  - **检测本机主题**：扫描系统已安装方案、桌面 / 下载 / 文档、`%SystemRoot%\Cursors` 以及手动选择的其他文件夹；支持 zip、已解压文件夹、散装 `.cur` / `.ani`，可勾选后导入。
- **一键隐藏指针（UG / 博图时挡住的提示立刻露出）**
  - 默认快捷键 `Ctrl + Alt + H`（可改）；隐藏后移动鼠标、点击、再按一次或 10 秒超时自动恢复。
  - 隐藏时把 17 类系统光标临时换成透明光标，恢复时重新换回当前主题的原生尺寸指针。
- **还原初始**：首次修改系统前自动保存原始指针注册表快照与辅助功能档位，随时一键还原。

## 使用

直接运行 `dist\CursorBox.exe`（Windows 11，已在 2560×1600 @150% 缩放 / DPI 144 环境实测）。  
关闭窗口会最小化到托盘继续提供快捷键；「还原初始」只影响指针设置，退出程序不会改动已应用的指针。

数据目录：`%LOCALAPPDATA%\CursorBox`

- `config.json`：基线快照、当前主题 / 尺寸、快捷键等
- `themes\<id>\`：主题库副本、预览帧、`sized\<px>\` 目标像素缓存（LRU 保留最近 2 档）

## 开发与构建

环境：Windows 11、Python 3.13。

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe tests\test_offscreen.py
build.bat
```

- `main.py`：程序入口（另有 `--import-zip`、`--screenshot` 开发模式）
- `cursorbox/cursor_build.py`：CUR / ANI 解析、内嵌尺寸挑选、DIB / PNG 解码、重采样与 RIFF 重建
- `cursorbox/theme_pack.py`：zip / 文件夹主题安装、角色映射、预览生成
- `cursorbox/detect.py`：本机主题检测
- `cursorbox/engine.py`：业务编排（主题库、尺寸生成、应用 / 还原、隐藏）
- `cursorbox/win32.py`：Win32 封装（热键、`SetSystemCursor`、`SystemParametersInfo`、注册表）
- `cursorbox/ui.py`：PySide6 界面与托盘
- `assets/`：图标（由 `make_app_icon` 生成）

## 说明

- 本工具不写 `HKLM`、不安装驱动、不注入进程，只使用当前用户注册表与公开 Win32 API。
- Windows 绘制系统光标时会按「基准尺寸 / 32」拉伸位图；本工具应用时把实时基准设为 32（1:1），直接换入目标像素原生位图，避免系统二次拉伸变糊。
- 若系统在锁屏 / 切换用户后重新加载了指针，重新启动 CursorBox 会自动按保存的尺寸再次换入原生位图；也可重新点一次「应用所选」。
- 不同 DPI 缩放下的物理像素换算由 Windows 处理，工具显示的 px 为光标位图的实际像素尺寸。

## 许可

[MIT](LICENSE) © 2026 Roguetoos
