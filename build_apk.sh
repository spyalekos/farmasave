#!/bin/bash
set -euo pipefail

BUILD_START_TS=$SECONDS

APP_NAME="PharmaSave"
PROJECT_NAME="farmasave"
APK_OUTPUT="build/apk/${APP_NAME}.apk"
ANDROID_STAGE="/tmp/farmasave_android_stage"

VERSION="$(uv run python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')"
BUILD_NUMBER="$(uv run python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["tool"]["flet"].get("build_number", 1))')"

echo "Cleaning previous Android build output..."
rm -rf build/flutter build/apk build/.hash app_bundle
mkdir -p build/apk

if [ -d "$ANDROID_STAGE" ]; then
    find "$ANDROID_STAGE" -maxdepth 1 -type f -delete
    rm -rf "$ANDROID_STAGE/src" "$ANDROID_STAGE/build/python-app" "$ANDROID_STAGE/build/.hash/package"
else
    mkdir -p "$ANDROID_STAGE"
fi

echo "Syncing dependencies..."
uv sync

echo "Preparing minimal Android source bundle..."
mkdir -p "$ANDROID_STAGE/src"
for FILE in pyproject.toml uv.lock README.md; do
    if [ -f "$FILE" ]; then
        cp -p "$FILE" "$ANDROID_STAGE/"
    fi
done

for PYFILE in src/main.py src/gui_flet.py src/database.py src/calculations.py src/models.py src/version.py; do
    if [ -f "$PYFILE" ]; then
        cp -p "$PYFILE" "$ANDROID_STAGE/src/"
    fi
done

if [ -d src/assets ]; then
    mkdir -p "$ANDROID_STAGE/src/assets"
    cp -rp src/assets/* "$ANDROID_STAGE/src/assets/"
fi

export _JAVA_OPTIONS="-Xmx768m -Xms128m -XX:MaxMetaspaceSize=512m -Dfile.encoding=UTF-8"
export GRADLE_OPTS="-Xmx768m -Xms128m -XX:MaxMetaspaceSize=512m -Dorg.gradle.daemon=false -Dorg.gradle.parallel=false -Dorg.gradle.workers.max=1 -Dorg.gradle.vfs.watch=false -Dkotlin.incremental=false -Dkotlin.compiler.execution.strategy=in-process"
export JAVA_HOME="/usr/lib/jvm/java-17-openjdk-amd64"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export FLET_CLI_SKIP_FLUTTER_DOCTOR=1
export SERIOUS_PYTHON_SITE_PACKAGES="$ANDROID_STAGE/build/site-packages"
export SERIOUS_PYTHON_APP="$ANDROID_STAGE/build/python-app"
FLUTTER_SDK_PATH="${FLUTTER_SDK_PATH:-$HOME/flutter/3.47.9}"
export PATH="$FLUTTER_SDK_PATH/bin:$ANDROID_HOME/platform-tools:$PATH"

echo "Phase 1: Staging Flutter & Python app for ${APP_NAME} ${VERSION} (${BUILD_NUMBER})..."
uv run python -c '
import sys
from flet_cli.commands.build import Command
import flet_cli.cli

class StageOnlyBuildCommand(Command):
    def run_flutter(self):
        print("Skipping run_flutter during staging phase.")

flet_cli.commands.build.Command = StageOnlyBuildCommand
sys.argv = [
    "flet", "build", "apk", "'"$ANDROID_STAGE"'",
    "--project", "'"$PROJECT_NAME"'",
    "--artifact", "'"$APP_NAME"'",
    "--product", "'"$APP_NAME"'",
    "--description", "PharmaSave - Διαχειριστής Φαρμάκων",
    "--org", "gr.spyalekos",
    "--bundle-id", "gr.spyalekos.farmasave",
    "--company", "SpyAlekos",
    "--copyright", "Copyright (C) 2026 SpyAlekos",
    "--arch", "arm64-v8a",
    "--split-per-abi",
    "--android-legacy-packaging",
    "--no-impeller",
    "--skip-flutter-doctor",
    "--cleanup-app",
    "--cleanup-app-files", ".pytest_cache", ".mypy_cache", "*.db",
    "--cleanup-packages",
    "--cleanup-package-files", "*.pyi", "py.typed", "tests", "test", "docs", "*.exe",
    "--build-version", "'"$VERSION"'",
    "--build-number", "'"$BUILD_NUMBER"'",
    "--android-adaptive-icon-background", "#080f0c",
    "--yes",
]
try:
    flet_cli.cli.main()
except SystemExit as e:
    if e.code not in (0, None, 1):
        raise
'

echo "Phase 2: Patching Gradle, Android Python bootstrap & low-RAM settings..."
PYTHON_DART="$ANDROID_STAGE/build/flutter/lib/python.dart"
if [ -f "$PYTHON_DART" ] && ! grep -q "_fix_android_soref" "$PYTHON_DART"; then
    uv run python -c '
p = "'"$PYTHON_DART"'"
s = open(p, "r", encoding="utf-8").read()
old = "import importlib.util, os, sys, traceback, types"
new = """import importlib.util, os, sys, traceback, types

def _fix_android_soref():
    if not sys.meta_path:
        return
    finder = sys.meta_path[0]
    if getattr(finder, "_native_dir", None) or getattr(finder, "_apk_prefix", None):
        return
    try:
        with open("/proc/self/maps", "r") as f:
            for line in f:
                if "libpython3." in line and ".so" in line:
                    path = line.strip().split()[-1]
                    if "!" in path:
                        finder._apk_prefix = path.rsplit("/", 1)[0] + "/"
                        os.environ["ANDROID_APK_NATIVE_PREFIX"] = finder._apk_prefix
                    else:
                        finder._native_dir = path.rsplit("/", 1)[0]
                        os.environ["ANDROID_NATIVE_LIBRARY_DIR"] = finder._native_dir
                    break
    except Exception:
        pass

_fix_android_soref()"""
assert old in s, "Anchor not found in python.dart"
open(p, "w", encoding="utf-8").write(s.replace(old, new, 1))
'
fi

APP_GRADLE="$ANDROID_STAGE/build/flutter/android/app/build.gradle.kts"
if [ -f "$APP_GRADLE" ]; then
    uv run python -c '
p = "'"$APP_GRADLE"'"
s = open(p, "r", encoding="utf-8").read()
if "isMinifyEnabled = false" not in s:
    if "buildTypes {" in s and "release {" in s:
        s = s.replace("release {", "release {\n            isMinifyEnabled = false\n            isShrinkResources = false", 1)
if "DuplicatesStrategy.EXCLUDE" not in s:
    s += "\ntasks.withType<Copy>().configureEach {\n    duplicatesStrategy = DuplicatesStrategy.EXCLUDE\n}\n"
open(p, "w", encoding="utf-8").write(s)
'
fi

GRADLE_PROPS="$ANDROID_STAGE/build/flutter/android/gradle.properties"
if [ -f "$GRADLE_PROPS" ]; then
    sed -i 's/^org\.gradle\.jvmargs=.*/org.gradle.jvmargs=-Xmx768m -XX:MaxMetaspaceSize=512m -XX:+UseSerialGC -Dfile.encoding=UTF-8/' "$GRADLE_PROPS"
    grep -q "^org.gradle.daemon=" "$GRADLE_PROPS" || echo "org.gradle.daemon=false" >> "$GRADLE_PROPS"
    grep -q "^org.gradle.parallel=" "$GRADLE_PROPS" || echo "org.gradle.parallel=false" >> "$GRADLE_PROPS"
    grep -q "^org.gradle.workers.max=" "$GRADLE_PROPS" || echo "org.gradle.workers.max=1" >> "$GRADLE_PROPS"
fi

echo "Phase 3: Building release APK (arm64-v8a)..."
(
    cd "$ANDROID_STAGE/build/flutter"
    flutter build apk --release \
        --target-platform=android-arm64 \
        --split-per-abi \
        --build-name="$VERSION" \
        --build-number="$BUILD_NUMBER" \
        --no-version-check \
        --suppress-analytics
)

SOURCE_APK="$ANDROID_STAGE/build/flutter/build/app/outputs/flutter-apk/app-arm64-v8a-release.apk"
if [ ! -f "$SOURCE_APK" ]; then
    echo "ERROR: APK artifact not found at $SOURCE_APK" >&2
    exit 1
fi

cp "$SOURCE_APK" "$APK_OUTPUT"
BUILD_ELAPSED=$((SECONDS - BUILD_START_TS))
ls -lh "$APK_OUTPUT"
echo "APK ready: $APK_OUTPUT (elapsed: ${BUILD_ELAPSED}s)"
