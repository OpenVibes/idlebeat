#!/bin/bash
# Build the Idlebeat Android app on the Mac.
#   ./build.sh test      unit tests
#   ./build.sh debug     debug APK (test hooks on, any server address allowed)
#   ./build.sh release   tests + signed release APK in dist/ (default)
set -euo pipefail
cd "$(dirname "$0")"

export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
[ -f local.properties ] || echo "sdk.dir=$ANDROID_HOME" > local.properties

# A local Gradle 8.11.1 if there is one (some networks refuse the wrapper's download), else the wrapper.
GRADLE=./gradlew
[ -x "$HOME/.local/opt/gradle-8.11.1/bin/gradle" ] && GRADLE="$HOME/.local/opt/gradle-8.11.1/bin/gradle"

case "${1:-release}" in
  test)  "$GRADLE" testDebugUnitTest ;;
  debug) "$GRADLE" assembleDebug && ls -la app/build/outputs/apk/debug/*.apk ;;
  release)
    [ -f keystore/key.properties ] || { echo "No signing key in keystore/ (key.properties + the .jks it names)." >&2; exit 1; }
    "$GRADLE" testDebugUnitTest assembleRelease
    ver=$(sed -n 's/.*versionName = "\(.*\)"/\1/p' app/build.gradle.kts)
    mkdir -p dist
    cp app/build/outputs/apk/release/app-release.apk "dist/Idlebeat-$ver.apk"
    "$ANDROID_HOME/build-tools/35.0.0/apksigner" verify --print-certs "dist/Idlebeat-$ver.apk" | grep -E "SHA-256|DN" | head -3
    ls -la "dist/Idlebeat-$ver.apk"
    ;;
  *) echo "usage: $0 [test|debug|release]" >&2; exit 2 ;;
esac
