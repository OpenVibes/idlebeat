#!/bin/bash
# Builds dist/Agent Manager.app (universal: Apple silicon + Intel) and dist/AgentManager-<version>.dmg.
# Ad-hoc signed, not notarised: the first launch needs right-click → Open.
set -euo pipefail
cd "$(dirname "$0")/.."
version="0.2.0"
app="dist/Agent Manager.app/Contents"
cache="${TMPDIR:-/tmp}/agent-manager-swift-cache"
rm -rf "dist/Agent Manager.app"
mkdir -p "$app/MacOS" "$app/Resources/web"
for arch in arm64 x86_64; do
  swiftc -parse-as-library -O -target "$arch-apple-macos14.0" -module-cache-path "$cache" macos/App.swift -o "dist/AgentManager-$arch"
done
lipo -create dist/AgentManager-arm64 dist/AgentManager-x86_64 -output "$app/MacOS/AgentManager"
rm dist/AgentManager-arm64 dist/AgentManager-x86_64
cp server/discovery.py "$app/Resources/"
cp web/* "$app/Resources/web/"
if [ -f macos/AppIcon.icns ]; then cp macos/AppIcon.icns "$app/Resources/"; fi
cat > "$app/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>NSAppleEventsUsageDescription</key><string>Start your selected agent in a new Terminal session.</string><key>CFBundleIdentifier</key><string>dev.openvibes.agentmanager</string><key>CFBundleExecutable</key><string>AgentManager</string><key>CFBundleName</key><string>Agent Manager</string><key>CFBundleDisplayName</key><string>Agent Manager</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleShortVersionString</key><string>$version</string><key>CFBundleVersion</key><string>2</string><key>CFBundleIconFile</key><string>AppIcon</string><key>NSHighResolutionCapable</key><true/><key>LSMinimumSystemVersion</key><string>14.0</string><key>LSApplicationCategoryType</key><string>public.app-category.developer-tools</string><key>NSAppTransportSecurity</key><dict><key>NSAllowsArbitraryLoads</key><true/></dict></dict></plist>
PLIST
codesign --force --sign - "dist/Agent Manager.app"
if [ "${1:-}" = "--dmg" ]; then
  stage=$(mktemp -d)
  cp -R "dist/Agent Manager.app" "$stage/"
  ln -s /Applications "$stage/Applications"
  rm -f "dist/AgentManager-$version.dmg"
  hdiutil create -quiet -volname "Agent Manager" -srcfolder "$stage" -ov -format UDZO "dist/AgentManager-$version.dmg"
  rm -rf "$stage"
  echo "dist/AgentManager-$version.dmg"
fi
