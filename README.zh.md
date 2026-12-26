# FarisPDF

[English](README.md) | **简体中文** | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

<img src="src/farispdf/assets/icon.png" width="120" alt="FarisPDF 图标">

FarisPDF 是一款使用 Python、PySide6 和 PyMuPDF 开发的 macOS PDF 阅读与编辑软件，原生支持 Apple Silicon 芯片，并提供六种语言的完整界面。

![FarisPDF 主界面](docs/screenshot.png)

## 功能

- **阅读与导航：** 打开 PDF、单页与连续滚动模式、页面缩略图、缩放与适合宽度、全屏、全文搜索及上一个/下一个结果、旋转页面、最近打开、加密 PDF 输入密码打开。
- **编辑与标注：** 添加、修改和删除文字；插入图片与手写签名；绘制矩形、椭圆、直线和箭头；高亮选中的文字；涂改选中的文字或框选区域；复制文字；打印与导出页面。
- **删除插入的对象：** 用「选择」工具点一下插入的图片、签名或图形，按 Delete 或 Backspace 键即可删除，也可以使用右键菜单。PDF 原有的图形不会被修改。
- **页面管理：** 插入空白页、复制/删除/上移或下移当前页、提取页面、导出页面。
- **大纲与书签：** PDF 自带的目录会直接显示；如果没有目录，会根据页面标题自动生成大纲。还可以添加个人书签，按文件保存在本机。
- **六种界面语言：** 简体中文、English、العربية（阿拉伯语，从右到左）、Deutsch、Français、Español。首次启动时会自动匹配系统语言，没有对应语言时默认使用英文；手动选择的语言会被记住。

## 下载与安装

下载最新版本：[FarisPDF 0.1.0（Apple Silicon / arm64）](https://github.com/Kboushi/farispdf/releases/latest)。

中文安装提示：[FarisPDF-0.1.0-arm64-zh.dmg](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-zh.dmg)。软件界面会自动跟随系统语言，选择不同语言的 DMG 只会改变安装窗口里的提示文字（其他语言：[English](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64.dmg)、[العربية](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-ar.dmg)、[Deutsch](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-de.dmg)、[Français](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-fr.dmg)、[Español](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-es.dmg)）。

1. 打开 `FarisPDF-0.1.0-arm64-zh.dmg`。
2. 将 **FarisPDF** 拖到 **Applications（应用程序）** 文件夹，然后推出磁盘映像。
3. 从「启动台」或「应用程序」打开 FarisPDF。

如果首次打开出现 **“Apple could not verify ‘FarisPDF’ is free of malware…”** 之类的提示，请点 **Done**（不要点 **Move to Trash**）。这是因为应用使用临时签名、未经过 Apple 公证，并不是检测到病毒。把 FarisPDF 放进「应用程序」后，在终端执行下面的命令去除隔离属性，然后重新打开应用即可：

```bash
xattr -dr com.apple.quarantine /Applications/FarisPDF.app
```

需要 Apple Silicon 芯片的 Mac（M1/M2/M3/M4，arm64）。

## 从源码构建

```bash
uv sync
uv run farispdf
./packaging/build_dmg.sh
```

`uv` 会自动使用 `.python-version` 中指定的 Python 3.15。构建脚本会生成六种语言的 DMG：`dist/FarisPDF-<version>-arm64.dmg`（英文安装提示）以及 `-zh`、`-ar`、`-de`、`-fr`、`-es` 本地化版本。

## 项目结构

```text
src/farispdf/__init__.py   应用主体代码
src/farispdf/i18n.py       六种语言的翻译
src/farispdf/assets/       应用图标
packaging/                 DMG 打包脚本与安装说明
```

## 隐私

FarisPDF 完全在本机运行。个人书签保存在 `~/Library/Application Support/FarisPDF/bookmarks.json`，PDF 文件不会被上传到任何地方。

## 许可证

版权所有 © 2026 Kboushi。

本项目采用 [Apache License 2.0](LICENSE) 许可协议。
