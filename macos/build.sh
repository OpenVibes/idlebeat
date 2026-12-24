#!/bin/bash
# Builds dist/Idlebeat.app (universal: Apple silicon + Intel) and dist/Idlebeat-<version>.dmg.
# Ad-hoc signed, not notarised: the first launch needs right-click → Open.
set -euo pipefail
cd "$(dirname "$0")/.."
version="0.7.0"
app="dist/Idlebeat.app/Contents"
cache="${TMPDIR:-/tmp}/idlebeat-swift-cache"
rm -rf "dist/Idlebeat.app"
mkdir -p "$app/MacOS" "$app/Resources/web" "$app/Resources/server/agents"
for arch in arm64 x86_64; do
  swiftc -parse-as-library -O -target "$arch-apple-macos14.0" -module-cache-path "$cache" macos/App.swift -o "dist/Idlebeat-$arch"
done
lipo -create dist/Idlebeat-arm64 dist/Idlebeat-x86_64 -output "$app/MacOS/Idlebeat"
rm dist/Idlebeat-arm64 dist/Idlebeat-x86_64
# The server's modules, for This Mac. Not the server's own command, the demo or the tests.
for f in server/*.py; do case "$f" in */test_*|*/demo.py|*/manager.py) ;; *) cp "$f" "$app/Resources/server/" ;; esac; done
cp server/agents/*.py "$app/Resources/server/agents/"
cp web/* "$app/Resources/web/"
if [ -f macos/AppIcon.icns ]; then cp macos/AppIcon.icns "$app/Resources/"; fi
cat > "$app/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>NSAppleEventsUsageDescription</key><string>Start your selected agent in a new Terminal session.</string><key>CFBundleIdentifier</key><string>dev.openvibes.idlebeat</string><key>CFBundleExecutable</key><string>Idlebeat</string><key>CFBundleName</key><string>Idlebeat</string><key>CFBundleDisplayName</key><string>Idlebeat</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleShortVersionString</key><string>$version</string><key>CFBundleVersion</key><string>7</string><key>CFBundleIconFile</key><string>AppIcon</string><key>NSHighResolutionCapable</key><true/><key>LSMinimumSystemVersion</key><string>14.0</string><key>LSApplicationCategoryType</key><string>public.app-category.developer-tools</string><key>NSAppTransportSecurity</key><dict><key>NSAllowsArbitraryLoads</key><true/></dict></dict></plist>
PLIST
codesign --force --sign - "dist/Idlebeat.app"
if [ "${1:-}" = "--dmg" ]; then
  stage=$(mktemp -d)
  cp -R "dist/Idlebeat.app" "$stage/"
  ln -s /Applications "$stage/Applications"
  rm -f "dist/Idlebeat-$version.dmg"
  hdiutil create -quiet -volname "Idlebeat" -srcfolder "$stage" -ov -format UDZO "dist/Idlebeat-$version.dmg"
  rm -rf "$stage"
  echo "dist/Idlebeat-$version.dmg"
fi
