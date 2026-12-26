# FarisPDF

**English** | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

<img src="src/farispdf/assets/icon.png" width="120" alt="FarisPDF icon">

FarisPDF is a macOS PDF viewer and editor built with Python, PySide6, and PyMuPDF. It runs natively on Apple Silicon Macs and includes a complete interface in six languages.

![FarisPDF main window](docs/screenshot.png)

## Features

- **Read and navigate:** open PDFs, single-page and continuous scrolling modes, page thumbnails, zoom and fit-to-width, fullscreen, text search with previous/next result, page rotation, recent files, and password-protected PDFs.
- **Edit and annotate:** add, edit, and delete text; insert images and handwritten signatures; draw rectangles, ellipses, lines, and arrows; highlight text; redact selected text or a selected area; copy text; and print or export pages.
- **Delete inserted objects:** click an inserted image, signature, or shape with the Select tool and press Delete or Backspace, or use the right-click menu. Original PDF artwork is never touched.
- **Manage pages:** insert a blank page, duplicate, delete, or move the current page, and extract or export pages.
- **Outline and bookmarks:** use the PDF's built-in outline when available; otherwise FarisPDF generates one automatically from headings. You can also add personal bookmarks that are stored locally for each file.
- **Six-language interface:** 简体中文, English, العربية (right-to-left), Deutsch, Français, and Español. On first launch FarisPDF matches your macOS system language when supported, otherwise it uses English; any language you pick manually is remembered.

## Download and install

Download the latest release: [FarisPDF 0.1.0 for Apple Silicon (arm64)](https://github.com/Kboushi/farispdf/releases/latest).

English installer: [FarisPDF-0.1.0-arm64.dmg](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64.dmg). Localized installer prompts are also available: [简体中文](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-zh.dmg), [العربية](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-ar.dmg), [Deutsch](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-de.dmg), [Français](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-fr.dmg), [Español](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-es.dmg). The app interface automatically follows your macOS language; the DMG choice only changes the prompt shown in the installer window.

1. Open `FarisPDF-0.1.0-arm64.dmg`.
2. Drag **FarisPDF** into the **Applications** folder, then eject the disk image.
3. Launch FarisPDF from Launchpad or Applications.

If macOS shows a warning such as **“Apple could not verify ‘FarisPDF’ is free of malware…”**, click **Done** (do not click **Move to Trash**). This happens because the app is ad-hoc signed and not notarized by Apple, not because malware was detected. With FarisPDF in Applications, run the following command in Terminal to remove the quarantine flag, then open the app again:

```bash
xattr -dr com.apple.quarantine /Applications/FarisPDF.app
```

Requires a Mac with Apple Silicon (M1/M2/M3/M4, arm64).

## Build from source

```bash
uv sync
uv run farispdf
./packaging/build_dmg.sh
```

`uv` automatically uses Python 3.15 as specified in `.python-version`. The build script generates six DMGs: `dist/FarisPDF-<version>-arm64.dmg` (English prompt) and the localized variants `-zh`, `-ar`, `-de`, `-fr`, `-es`.

## Project layout

```text
src/farispdf/__init__.py   Application code
src/farispdf/i18n.py       Translations for six languages
src/farispdf/assets/       Application icons
packaging/                 DMG build scripts and installation notes
```

## Privacy

FarisPDF works locally. Personal bookmarks are stored in `~/Library/Application Support/FarisPDF/bookmarks.json`; your PDF files are never uploaded anywhere.

## License

Copyright © 2026 Kboushi.

Licensed under the [Apache License, Version 2.0](LICENSE).
