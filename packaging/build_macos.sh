#!/bin/bash
# 构建 "Gigaseal.app" 并打包为 .dmg（在 macOS 上运行；CI 与本地通用）
# 先安装依赖：pip install -r requirements.txt pyinstaller
set -euo pipefail
cd "$(dirname "$0")/.."

APP="Gigaseal"
ARCH="$(uname -m)"
VERSION="$(${PYTHON:-python3} -c 'import re;print(re.search(r"__version__ = \"(.*?)\"", open("abfview.py").read()).group(1))')"
DMG="dist/Gigaseal-${VERSION}-macOS-${ARCH}.dmg"
echo "==> Gigaseal ${VERSION} (${ARCH})"

rm -rf build dist
# 1024 px 的 png → icns（图标本身由 packaging/make_icons.py 画）
make_icns() {
  local src="$1" out="$2" set="build/$(basename "$2" .icns).iconset"
  mkdir -p "$set"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$src" --out "$set/icon_${s}x${s}.png" >/dev/null
    sips -z $((s * 2)) $((s * 2)) "$src" --out "$set/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$set" -o "$out"
}
make_icns assets/icon.png build/icon.icns
make_icns assets/abf_doc.png build/abf_doc.icns

${PYTHON:-python3} -m PyInstaller --noconfirm --windowed --name "$APP" \
  --icon build/icon.icns \
  --osx-bundle-identifier io.github.sigmapj.gigaseal \
  --exclude-module matplotlib --exclude-module tkinter \
  abfview.py

PLIST="dist/$APP.app/Contents/Info.plist"
cp build/abf_doc.icns "dist/$APP.app/Contents/Resources/abf_doc.icns"  # Finder 里 .abf 文件的图标
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
plutil -replace NSHighResolutionCapable -bool true "$PLIST"
plutil -replace UTImportedTypeDeclarations -json '[{"UTTypeIdentifier":"com.axon.abf","UTTypeDescription":"Axon Binary File","UTTypeConformsTo":["public.data"],"UTTypeIconFile":"abf_doc.icns","UTTypeTagSpecification":{"public.filename-extension":["abf","ABF"]}}]' "$PLIST"
plutil -replace CFBundleDocumentTypes -json '[{"CFBundleTypeName":"Axon Binary File","CFBundleTypeRole":"Viewer","CFBundleTypeIconFile":"abf_doc.icns","LSHandlerRank":"Owner","LSItemContentTypes":["com.axon.abf"]}]' "$PLIST"
codesign --force --deep --sign - "dist/$APP.app"

echo "==> DMG"
mkdir -p build/dmg
cp -R "dist/$APP.app" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -volname "$APP" -srcfolder build/dmg -ov -format UDZO "$DMG"
echo "$DMG"
