#!/bin/bash
# 构建 "ABF Viewer.app" 并打包为 .dmg（在 macOS 上运行；CI 与本地通用）
# 先安装依赖：pip install -r requirements.txt pyinstaller
set -euo pipefail
cd "$(dirname "$0")/.."

APP="ABF Viewer"
ARCH="$(uname -m)"
VERSION="$(${PYTHON:-python3} -c 'import re;print(re.search(r"__version__ = \"(.*?)\"", open("abfview.py").read()).group(1))')"
DMG="dist/ABF-Viewer-${VERSION}-macOS-${ARCH}.dmg"
echo "==> ABF Viewer ${VERSION} (${ARCH})"

rm -rf build dist
mkdir -p build/icon.iconset
for s in 16 32 128 256 512; do
  sips -z $s $s assets/icon.png --out "build/icon.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) assets/icon.png --out "build/icon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns build/icon.iconset -o build/icon.icns

${PYTHON:-python3} -m PyInstaller --noconfirm --windowed --name "$APP" \
  --icon build/icon.icns \
  --osx-bundle-identifier io.github.sigmapj.abfview \
  --exclude-module matplotlib --exclude-module tkinter \
  abfview.py

PLIST="dist/$APP.app/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
plutil -replace NSHighResolutionCapable -bool true "$PLIST"
plutil -replace UTImportedTypeDeclarations -json '[{"UTTypeIdentifier":"com.axon.abf","UTTypeDescription":"Axon Binary File","UTTypeConformsTo":["public.data"],"UTTypeTagSpecification":{"public.filename-extension":["abf","ABF"]}}]' "$PLIST"
plutil -replace CFBundleDocumentTypes -json '[{"CFBundleTypeName":"Axon Binary File","CFBundleTypeRole":"Viewer","LSHandlerRank":"Owner","LSItemContentTypes":["com.axon.abf"]}]' "$PLIST"
codesign --force --deep --sign - "dist/$APP.app"

echo "==> DMG"
mkdir -p build/dmg
cp -R "dist/$APP.app" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -volname "$APP" -srcfolder build/dmg -ov -format UDZO "$DMG"
echo "$DMG"
