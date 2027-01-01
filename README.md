# CursorMagic V1.5

自用的 Windows 11 鼠标指针工具箱：**真实像素放大 / 缩小**、**指针主题包管理**、**快捷键切换主题**、**全局快捷键一键隐藏指针**。  
单进程 · 免管理员 · 空闲零轮询 · 比安奇绿极简界面（V1.5 全新双栏工作台设计，说明见 [docs/DESIGN.md](docs/DESIGN.md)）。  
仓库：<https://github.com/Roguetoos/CursorMagic>

![界面截图](docs/screenshot.png)

## 功能

- **界面（V1.5 重新设计）**
  - 双栏工作台：左栏「指针大小 + 一键隐藏」主操作，右栏「主题库」预览、应用与快捷轮换；比安奇绿 Celeste Atelier 设计系统（`docs/DESIGN.md`）。
  - 主题库列表自绘行：复选框（参与快捷切换）+ 图标 + 元信息 + 「使用中」胶囊；支持悬停、选中、键盘焦点与空状态。
  - 全部原有功能与数据目录保持不变，自动沿用现有主题库、快捷键与开机自启动设置。
- **自定义指针大小（32–256 px，16 px 一档）**
  - 不再只改注册表 `CursorBaseSize`：主题内嵌原生档位直接无损取图，其余档位用高清原生帧 LANCZOS 重采样，重建只含目标像素的 `.ani` / `.cur`（保留帧数、帧率、热点与动画序列）。
  - 应用时按目标像素通过 `LoadImage + SetSystemCursor` 换入 17 类系统光标，并把方案 / 尺寸同步到注册表；CursorMagic 启动时会按保存尺寸再次换入原生位图（锁屏 / 切换用户后系统若重新加载了指针也能恢复）。应用后状态栏会标注「原生高清 / 高清重采样 / 低清源放大」。
- **指针主题管理**
  - 导入主题压缩包（zip）：**原件会移入统一的主题包文件夹 `文档\CursorMagic\主题包`**（同内容包自动去重、重名不同内容自动加序号），主题库只记录包引用与预览；生成尺寸时按需从包内读取对应角色文件，不再常驻一份解压源文件。`Install.inf` 只当文本读取，绝不执行。
  - 界面右上「主题包文件夹」可一键打开统一文件夹；「删除所选」只移除主题库条目与尺寸缓存，**主题包仍保留在文件夹里**，之后可随时重新导入。
  - 列表预览（按主题帧率播放动画）、一键「应用所选」。
  - **检测本机主题**：扫描系统已安装方案、桌面 / 下载 / 文档、`%SystemRoot%\Cursors` 以及手动选择的其他文件夹；支持 zip、已解压文件夹、散装 `.cur` / `.ani`，可勾选后导入。
- **快捷切换主题（全局快捷键轮换）**
  - 默认快捷键 `Ctrl + Alt + S`（界面「快捷切换」处可改）：按当前指针大小切换到下一套参与轮换的主题，最后一套后自动回到第一套。
  - **选择参与主题**：主题列表每一项左侧有复选框，勾选即加入轮换；未自定义时默认全部主题参与，取消勾选后会记住你的选择。删除主题时自动从轮换列表移除。
  - 状态栏会显示「已切换「主题名」 · 96 px · 轮换 2/3」；托盘菜单也可点击「快捷切换主题」。
- **一键隐藏指针（UG / 博图时挡住的提示立刻露出）**
  - 默认快捷键 `Ctrl + Alt + H`（可改）；隐藏后移动鼠标、点击、再按一次或 10 秒超时自动恢复。
  - 隐藏时把 17 类系统光标临时换成透明光标，恢复时重新换回当前主题的原生尺寸指针。
- **开机自启动（可选）**：界面右上角「开机自启动：开 / 关」一键开关。开启后写入当前用户启动项 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，登录 Windows 时静默在托盘启动（不弹主窗口），并按保存的尺寸自动校准已应用的指针主题；关闭即删除该启动项。也可用命令行 `CursorMagic.exe --autostart on|off` 设置。
- **还原初始**：首次修改系统前自动保存原始指针注册表快照与辅助功能档位，随时一键还原。

## 从 CursorBox 升级

V1.0 / V1.1 曾用名 CursorBox；自 V1.2 起统一更名为 CursorMagic。首次启动时自动迁移旧数据（无需手动操作）：

- `%LOCALAPPDATA%\CursorBox` → `%LOCALAPPDATA%\CursorMagic`
- `文档\CursorBox\主题包` → `文档\CursorMagic\主题包`
- 已应用的指针主题与尺寸保持不变；从新版重新应用一次即可把注册表路径更新到新目录

## 使用

直接运行 `dist\CursorMagic.exe`（Windows 11，已在 2560×1600 @150% 缩放 / DPI 144 环境实测）。  
关闭窗口会最小化到托盘继续提供快捷键；「还原初始」只影响指针设置，退出程序不会改动已应用的指针。

数据目录：`%LOCALAPPDATA%\CursorMagic`

- `config.json`：基线快照、当前主题 / 尺寸、快捷键等（`hotkey` 隐藏指针、`quick_hotkey` 切换主题、`quick_themes` 参与轮换的主题 id 列表，`null` 表示全部；`packs_dir` 可自定义统一主题包文件夹）
- `themes\<id>\`：主题库条目（`theme.json`、预览帧、`sized\<px>\` 目标像素缓存，LRU 保留最近 2 档）；zip 导入的主题不再保存 `files\` 解压源，文件夹 / 已安装方案导入的主题仍复制 17 个指针文件到 `files\`

统一主题包文件夹：`文档\CursorMagic\主题包`（跟随系统“文档”实际位置）

- 只存放导入过的主题包 zip（原文件名；重名且内容不同时追加 ` (2)`、` (3)`…）
- 主题尺寸缓存仍然按需生成在 `%LOCALAPPDATA%\CursorMagic\themes\<id>\sized\<px>\`；若某套主题的 zip 被手动移走，已缓存的 2 档尺寸仍可用，换其他尺寸会提示「主题包文件缺失」

## 开发与构建

环境：Windows 11、Python 3.13。

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe tests\test_offscreen.py
build.bat
```

- `main.py`：程序入口（另有 `--import-zip`、`--autostart on|off`、`--minimized`、`--screenshot`、`--packs-dir` 模式）
- `cursormagic/cursor_build.py`：CUR / ANI 解析、内嵌尺寸挑选、DIB / PNG 解码、重采样与 RIFF 重建
- `cursormagic/theme_pack.py`：zip / 文件夹主题安装、角色映射、预览生成
- `cursormagic/detect.py`：本机主题检测
- `cursormagic/engine.py`：业务编排（主题库、尺寸生成、应用 / 还原、隐藏）
- `cursormagic/win32.py`：Win32 封装（热键、`SetSystemCursor`、`SystemParametersInfo`、注册表）
- `cursormagic/ui.py`：PySide6 界面与托盘（设计 token、自绘列表行、检测对话框）
- `docs/DESIGN.md`：UI 设计系统与组件规范（配色 / 字号 / 间距 / 状态）
- `assets/`：图标（由 `make_app_icon` 生成）

## 说明

- 本工具不写 `HKLM`、不安装驱动、不注入进程，只使用当前用户注册表与公开 Win32 API。
- Windows 绘制系统光标时会按「基准尺寸 / 32」拉伸位图；本工具应用时把实时基准设为 32（1:1），直接换入目标像素原生位图，避免系统二次拉伸变糊。
- 若系统在锁屏 / 切换用户后重新加载了指针，重新启动 CursorMagic 会自动按保存的尺寸再次换入原生位图；也可重新点一次「应用所选」。
- 不同 DPI 缩放下的物理像素换算由 Windows 处理，工具显示的 px 为光标位图的实际像素尺寸。

## 许可

[MIT](LICENSE) © 2026 Roguetoos
