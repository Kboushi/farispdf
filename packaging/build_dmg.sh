#!/bin/zsh
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="FarisPDF"
BUNDLE_ID="com.farispdf.FarisPDF"
VERSION="$(sed -n 's/^version = "\([^"]*\)".*/\1/p' "$ROOT/pyproject.toml" | head -1)"
VERSION="${VERSION:-0.1.0}"
ARCH="$(uname -m)"
DIST="$ROOT/dist"
BUILD="$ROOT/build"
ICON_SRC="$ROOT/src/farispdf/assets/icon.png"
ICONSET="$BUILD/icon.iconset"
ICON="$BUILD/icon.icns"
STAGE="$BUILD/dmg"
RW_DMG="$BUILD/$APP_NAME-rw.dmg"
BG_ROOT="$BUILD/dmg_bg"
DMG_LANGS=(en zh ar de fr es)

for tool in uv sips iconutil tiffutil hdiutil codesign osascript /usr/libexec/PlistBuddy; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "缺少工具：$tool" >&2
    exit 1
  fi
done

if [ -d "/Volumes/$APP_NAME" ]; then
  echo "检测到 /Volumes/$APP_NAME 已挂载，请先推出它再重新运行。" >&2
  exit 1
fi

echo "==> 清理旧构建产物"
rm -rf "$ICONSET" "$ICON" "$STAGE" "$BUILD/pyinstaller" "$BG_ROOT"
rm -rf "$DIST/$APP_NAME.app" "$RW_DMG"
for lang in $DMG_LANGS; do
  if [ "$lang" = "en" ]; then
    rm -f "$DIST/$APP_NAME-$VERSION-$ARCH.dmg"
  else
    rm -f "$DIST/$APP_NAME-$VERSION-$ARCH-$lang.dmg"
  fi
done
mkdir -p "$ICONSET" "$DIST" "$STAGE/.background"

echo "==> 生成应用图标 icon.icns"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  sips -z "$((size * 2))" "$((size * 2))" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$ICON"

echo "==> 用 PyInstaller 构建独立的 $APP_NAME.app"
cd "$ROOT"
uv run --with pyinstaller pyinstaller \
  --noconfirm --clean --windowed \
  --name "$APP_NAME" \
  --icon "$ICON" \
  --paths "$ROOT/src" \
  --add-data "$ROOT/src/farispdf/assets:farispdf/assets" \
  --osx-bundle-identifier "$BUNDLE_ID" \
  --distpath "$DIST" \
  --workpath "$BUILD/pyinstaller/work" \
  --specpath "$BUILD/pyinstaller" \
  "$ROOT/packaging/launcher.py"

APP="$DIST/$APP_NAME.app"
PLIST="$APP/Contents/Info.plist"

echo "==> 写入版本号 $VERSION 并重新签名"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST"
codesign --force --deep -s - "$APP"
codesign --verify --deep --strict "$APP"

echo "==> 准备 DMG 内容与六种语言背景"
cp -R "$APP" "$STAGE/$APP_NAME.app"
ln -s /Applications "$STAGE/Applications"
QT_QPA_PLATFORM=offscreen uv run python "$ROOT/packaging/make_dmg_background.py" "$BG_ROOT"

echo "==> 生成六种语言的 DMG"
for lang in $DMG_LANGS; do
  if [ "$lang" = "en" ]; then
    DMG="$DIST/$APP_NAME-$VERSION-$ARCH.dmg"
  else
    DMG="$DIST/$APP_NAME-$VERSION-$ARCH-$lang.dmg"
  fi

  echo
  echo "---- [$lang] $(basename "$DMG") ----"
  rm -f "$STAGE/.background/background.tiff"
  tiffutil -cathidpicheck "$BG_ROOT/$lang/background.png" "$BG_ROOT/$lang/background@2x.png" \
    -out "$STAGE/.background/background.tiff" >/dev/null

  echo "==> 生成可读写 DMG 并设置 Finder 窗口布局"
  rm -f "$RW_DMG"
  hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDRW -fs HFS+ "$RW_DMG" >/dev/null
  MOUNT_DIR="$(hdiutil attach -noverify -noautoopen -readwrite "$RW_DMG" | tail -1 | awk -F'\t' '{print $NF}')"
  if [ ! -d "$MOUNT_DIR" ]; then
    echo "挂载 DMG 失败：$MOUNT_DIR" >&2
    exit 1
  fi
  if ! osascript <<APPLESCRIPT
tell application "Finder"
  tell disk "$APP_NAME"
    open
    set current view of container window to icon view
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set the bounds of container window to {300, 164, 960, 612}
    set viewOptions to the icon view options of container window
    set arrangement of viewOptions to not arranged
    set icon size of viewOptions to 128
    set background picture of viewOptions to file ".background:background.tiff"
    set position of item "$APP_NAME.app" of container window to {170, 195}
    set position of item "Applications" of container window to {490, 195}
    update without registering applications
    delay 1
    close
  end tell
end tell
APPLESCRIPT
  then
    hdiutil detach "$MOUNT_DIR" -force >/dev/null 2>&1 || true
    echo "设置 Finder 窗口布局失败（需要允许终端/当前程序控制 Finder）。" >&2
    exit 1
  fi
  sleep 1
  if ! hdiutil detach "$MOUNT_DIR" >/dev/null 2>&1; then
    sleep 2
    hdiutil detach "$MOUNT_DIR" -force >/dev/null
  fi

  echo "==> 压缩为只读 DMG：$DMG"
  hdiutil convert "$RW_DMG" -format UDZO -imagekey zlib-level=9 -o "$DMG" >/dev/null
  rm -f "$RW_DMG"
done
rm -rf "$BG_ROOT"

echo
echo "构建完成："
for lang in $DMG_LANGS; do
  if [ "$lang" = "en" ]; then
    DMG="$DIST/$APP_NAME-$VERSION-$ARCH.dmg"
  else
    DMG="$DIST/$APP_NAME-$VERSION-$ARCH-$lang.dmg"
  fi
  ls -lh "$DMG"
  echo "SHA-256（$lang）：$(shasum -a 256 "$DMG" | awk '{print $1}')"
done
