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

for PYFILE in src/main.py src/gui_flet.py src/database.py src/calculations.py src/models.py src/version.py src/sync_service.py; do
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
    "--android-permissions", "android.permission.INTERNET=true", "android.permission.CAMERA=true",
    "--deep-linking-scheme", "pharmasave",
    "--deep-linking-host", "scan",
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
if "zxing-android-embedded" not in s:
    if "dependencies {" in s:
        s = s.replace("dependencies {", "dependencies {\n    implementation(\"com.journeyapps:zxing-android-embedded:4.3.0\")", 1)
    else:
        s += "\ndependencies {\n    implementation(\"com.journeyapps:zxing-android-embedded:4.3.0\")\n}\n"
if "DuplicatesStrategy.EXCLUDE" not in s:
    s += "\ntasks.withType<Copy>().configureEach {\n    duplicatesStrategy = DuplicatesStrategy.EXCLUDE\n}\n"
open(p, "w", encoding="utf-8").write(s)
'
fi

MANIFEST_XML="$ANDROID_STAGE/build/flutter/android/app/src/main/AndroidManifest.xml"
if [ -f "$MANIFEST_XML" ]; then
    uv run python -c '
p = "'"$MANIFEST_XML"'"
s = open(p, "r", encoding="utf-8").read()
if "usesCleartextTraffic" not in s:
    s = s.replace("<application", "<application\n        android:usesCleartextTraffic=\"true\"", 1)
open(p, "w", encoding="utf-8").write(s)
'
fi

MAIN_KT="$ANDROID_STAGE/build/flutter/android/app/src/main/kotlin/gr/spyalekos/farmasave/MainActivity.kt"
if [ -f "$MAIN_KT" ]; then
    cat << 'EOF' > "$MAIN_KT"
package gr.spyalekos.farmasave

import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.os.Bundle
import com.journeyapps.barcodescanner.CaptureActivity
import io.flutter.embedding.android.FlutterFragmentActivity
import java.io.OutputStreamWriter
import java.net.Socket
import kotlin.math.hypot

class MainActivity : FlutterFragmentActivity() {
    companion object {
        private const val SCAN_REQ_CODE = 49374
        private const val PHONE_MAX_DIAGONAL_INCHES = 7.2
    }

    private var pendingPort: Int? = null

    private fun isPhoneScreen(ctx: Context): Boolean {
        val dm = ctx.resources.displayMetrics
        val xdpi = if (dm.xdpi > 0f) dm.xdpi.toDouble() else dm.densityDpi.toDouble()
        val ydpi = if (dm.ydpi > 0f) dm.ydpi.toDouble() else dm.densityDpi.toDouble()
        val wIn = dm.widthPixels.toDouble() / xdpi
        val hIn = dm.heightPixels.toDouble() / ydpi
        return hypot(wIn, hIn) <= PHONE_MAX_DIAGONAL_INCHES
    }

    override fun attachBaseContext(newBase: Context) {
        if (isPhoneScreen(newBase) && newBase.resources.configuration.fontScale != 1.0f) {
            val config = Configuration(newBase.resources.configuration)
            config.fontScale = 1.0f
            super.attachBaseContext(newBase.createConfigurationContext(config))
        } else {
            super.attachBaseContext(newBase)
        }
    }

    @Suppress("DEPRECATION")
    private fun ensurePhoneFontScaleLocked() {
        if (isPhoneScreen(this) && resources.configuration.fontScale != 1.0f) {
            val config = Configuration(resources.configuration)
            config.fontScale = 1.0f
            resources.updateConfiguration(config, resources.displayMetrics)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        ensurePhoneFontScaleLocked()
        super.onCreate(savedInstanceState)
        handleScanIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        ensurePhoneFontScaleLocked()
    }

    @Suppress("DEPRECATION")
    override fun onConfigurationChanged(newConfig: Configuration) {
        val cfg = if (isPhoneScreen(this) && newConfig.fontScale != 1.0f) {
            Configuration(newConfig).apply { fontScale = 1.0f }
        } else {
            newConfig
        }
        super.onConfigurationChanged(cfg)
        ensurePhoneFontScaleLocked()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleScanIntent(intent)
    }

    private fun handleScanIntent(intent: Intent?) {
        val data = intent?.data ?: return
        if (data.scheme == "pharmasave" && data.host == "scan") {
            val port = data.getQueryParameter("port")?.toIntOrNull() ?: return
            pendingPort = port
            val scanIntent = Intent(this, CaptureActivity::class.java)
            @Suppress("DEPRECATION")
            startActivityForResult(scanIntent, SCAN_REQ_CODE)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == SCAN_REQ_CODE) {
            val port = pendingPort ?: return
            pendingPort = null
            val resultText = if (resultCode == RESULT_OK) {
                data?.getStringExtra("SCAN_RESULT") ?: ""
            } else {
                ""
            }
            Thread {
                try {
                    Socket("127.0.0.1", port).use { sock ->
                        val writer = OutputStreamWriter(sock.getOutputStream(), Charsets.UTF_8)
                        writer.write(resultText + "\n")
                        writer.flush()
                    }
                } catch (_: Exception) {
                }
            }.start()
        }
    }
}
EOF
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
