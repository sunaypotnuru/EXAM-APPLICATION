#!/usr/bin/env bash
# ==============================================================================
# Build native macOS Student & Faculty desktop installers via Nuitka + PySide6
#   - Student: ExamProctor.app + com.examproctor.daemon (.pkg + .pkg-wrapped .dmg)
#   - Faculty: ExamProctor Faculty.app (.dmg + .pkg, zero exam lockdown / daemon)
# Supports Apple Silicon (arm64) & Intel (x86_64).
# Optional env vars:
#   VERSION="1.0.0"
#   BUILD_TARGET="all"   # all | student | faculty
#   DEFAULT_SERVER_URL="http://10.0.11.154:8473"
#   CODESIGN_IDENTITY="Developer ID Application: ..."
#   INSTALLER_SIGN_IDENTITY="Developer ID Installer: ..."
#   NOTARY_PROFILE="ExamProctorNotary"
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
VERSION="${VERSION:-1.0.0}"
BUILD_TARGET="${BUILD_TARGET:-all}"
DEFAULT_SERVER_URL="${DEFAULT_SERVER_URL:-http://10.0.11.154:8473}"
ARCH="${MACOS_ARCH:-$(uname -m)}"
HOST_ARCH="$(uname -m)"
PY_ARCH="$("$PYTHON_BIN" -c 'import platform; print(platform.machine())')"
if [ "$ARCH" != "$PY_ARCH" ]; then
  echo "::error::Target MACOS_ARCH ($ARCH) does not match Python build architecture ($PY_ARCH). Run under arch -${ARCH} with matching Python."
  exit 1
fi

WORK_DIR="$REPO_ROOT/build/macos"
OUT_DIR="$WORK_DIR/out"
ICON_DIR="$REPO_ROOT/installer/assets"
ENTITLEMENTS="$REPO_ROOT/installer/macos/entitlements.plist"

rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR" "$OUT_DIR" "$ICON_DIR"

echo "=== [1/7] Checking macOS build dependencies ==="
"$PYTHON_BIN" -c "import PySide6, PySide6.QtWebEngineWidgets, PySide6.QtQuickWidgets, nuitka, nuitka.Version, psutil, certifi; print(f'MAC BUILD DEPS OK: PySide6={PySide6.__version__} Nuitka={nuitka.Version.getNuitkaVersion()}')"

echo "=== [2/7] Generating App Icon (.icns / .png / .ico) ==="
"$PYTHON_BIN" "$REPO_ROOT/installer/generate_icons.py" "$ICON_DIR"
ICONSET_DIR="$WORK_DIR/ExamProctor.iconset"
mkdir -p "$ICONSET_DIR"
for sz in 16 32 64 128 256 512; do
  sips -z "$sz" "$sz" "$ICON_DIR/ExamProctor.png" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null
  sips -z $((sz*2)) $((sz*2)) "$ICON_DIR/ExamProctor.png" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET_DIR" -o "$ICON_DIR/ExamProctor.icns"

BUILD_CONFIG="$REPO_ROOT/client_agent/_build_config.py"
cleanup_build_cfg() {
  rm -f "$BUILD_CONFIG"
}
trap cleanup_build_cfg EXIT

write_build_config() {
  local role="$1"
  local edition="$2"
  "$PYTHON_BIN" - <<PY
import hashlib
from datetime import datetime, timezone
from pathlib import Path
ca_dir = Path("$REPO_ROOT") / "client_agent"
h = hashlib.sha256()
h.update("$VERSION".encode("utf-8"))
for fn in ("app_main.py","logging_setup.py","posix_daemon.py","proctor_agent.py","proctor_agent_posix.py","web_shell.py","windows_service.py"):
    p = ca_dir / fn
    h.update(f"\n--{fn}--\n".encode("utf-8"))
    if p.is_file():
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
bundle_hash = h.hexdigest()[:24]
build_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
Path("$BUILD_CONFIG").write_text(
    f'DEFAULT_SERVER_URL = {repr("$DEFAULT_SERVER_URL")}\n'
    f'BUILD_VERSION = {repr("$VERSION")}\n'
    f'BUILD_ID = {repr(build_id)}\n'
    f'AGENT_BUNDLE_HASH = {repr(bundle_hash)}\n'
    f'APP_ROLE = {repr("$role")}\n'
    f'BUILD_EDITION = {repr("$edition")}\n',
    encoding="utf-8",
)
PY
}

prune_locales() {
  local app_dir="$1"
  find "$app_dir" -type d -name "qtwebengine_locales" | while read -r ldir; do
    find "$ldir" -type f -name "*.pak" ! -name "en-US.pak" ! -name "en-GB.pak" -delete 2>/dev/null || true
  done
}

sign_app_inside_out() {
  local app_dir="$1"
  local id="$2"
  local ent_plist="${3:-$ENTITLEMENTS}"
  local sign_id="${id:-"-"}"

  _codesign_one() {
    local target="$1"
    local ent_mode="${2:-yes}"
    local chosen_ent="$ent_plist"
    if [ "$ent_mode" = "webengine" ]; then
      chosen_ent="$REPO_ROOT/installer/macos/entitlements-webengine.plist"
      [ -f "$chosen_ent" ] || chosen_ent="$ent_plist"
      ent_mode="yes"
    fi
    if [ -n "$id" ]; then
      if [ "$ent_mode" = "yes" ]; then
        codesign --force --options runtime --timestamp --entitlements "$chosen_ent" --sign "$sign_id" "$target"
      else
        codesign --force --options runtime --timestamp --sign "$sign_id" "$target"
      fi
    else
      if [ "$ent_mode" = "yes" ]; then
        codesign --force --entitlements "$chosen_ent" --sign - "$target"
      else
        codesign --force --sign - "$target"
      fi
    fi
  }

  if [ -n "$id" ]; then
    echo "Signing binaries inside-out with Developer ID: $id ..."
  else
    echo "Applying inside-out ad-hoc signature with entitlements (local lab mode)..."
  fi

  # 1. Dynamic libraries and Python extension modules
  while IFS= read -r -d '' bin_p; do
    _codesign_one "$bin_p" "no"
  done < <(find "$app_dir/Contents" \( -name "*.dylib" -o -name "*.so" \) -print0)

  # 2. Inner binaries BEFORE enclosing .app/.framework bundles.
  # Apply entitlements ONLY to Mach-O executables (MH_EXECUTE); sign LaunchDaemon without GUI/JIT entitlements
  # and QtWebEngineProcess with minimal JIT/V8 entitlements.
  while IFS= read -r -d '' exe_p; do
    local f_desc
    f_desc="$(file -b "$exe_p" 2>/dev/null || true)"
    case "$f_desc" in
      *Mach-O*executable*)
        case "$exe_p" in
          */examproctor-daemon) _codesign_one "$exe_p" "no" ;;
          *QtWebEngineProcess*) _codesign_one "$exe_p" "webengine" ;;
          *) _codesign_one "$exe_p" "yes" ;;
        esac
        ;;
      *Mach-O*)
        _codesign_one "$exe_p" "no"
        ;;
    esac
  done < <(find "$app_dir/Contents" -type f -perm +111 ! -name "*.dylib" ! -name "*.so" -print0)

  # 3. Nested helper .app bundles (e.g. QtWebEngineProcess.app) & .framework bundles deepest-first
  while IFS= read -r bundle_p; do
    [ -n "$bundle_p" ] || continue
    case "$bundle_p" in
      *.framework) _codesign_one "$bundle_p" "no" ;;
      *QtWebEngineProcess.app) _codesign_one "$bundle_p" "webengine" ;;
      *) _codesign_one "$bundle_p" "yes" ;;
    esac
  done < <(find "$app_dir/Contents" \( -name "*.app" -o -name "*.framework" \) -type d | awk '{ print length($0), $0 }' | sort -rn | cut -d' ' -f2-)

  # 4. Finally sign outer .app bundle
  _codesign_one "$app_dir" "yes"
}

verify_signed_app() {
  local app_dir="$1"
  codesign --verify --deep --strict --verbose=2 "$app_dir"
  if [ -f "$app_dir/Contents/Helpers/daemon/examproctor-daemon" ]; then
    codesign --verify --strict --verbose=2 "$app_dir/Contents/Helpers/daemon/examproctor-daemon"
  fi
}

plist_set() {
  local plist_path="$1"
  local key_path="$2"
  local val_type="$3"
  local val="$4"
  /usr/libexec/PlistBuddy -c "Set :${key_path} ${val}" "$plist_path" 2>/dev/null || \
    /usr/libexec/PlistBuddy -c "Add :${key_path} ${val_type} ${val}" "$plist_path"
}

notarize_and_staple() {
  local target="$1"
  if [ -n "${NOTARY_PROFILE:-}" ]; then
    echo "Submitting $target to Apple Notary service..."
    xcrun notarytool submit "$target" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$target"
  fi
}

create_dmg_with_retry() {
  local vol_name="$1"
  local src_dir="$2"
  local out_dmg="$3"
  local attempt
  for attempt in 1 2 3 4 5; do
    rm -f "$out_dmg"
    # Spotlight/diskimages-helper on macOS CI runners can transiently hold the volume busy during UDZO creation.
    if hdiutil create -volname "$vol_name" -srcfolder "$src_dir" -ov -format UDZO -imagekey zlib-level=1 "$out_dmg"; then
      return 0
    fi
    echo "hdiutil create failed (attempt ${attempt}/5), detaching any stale mount and retrying..." >&2
    hdiutil detach "/Volumes/${vol_name}" -force >/dev/null 2>&1 || true
    sleep $((attempt * 3))
  done
  return 1
}

export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-12.0}"
NUITKA_JOBS="${NUITKA_JOBS:-$(sysctl -n hw.ncpu 2>/dev/null || echo 4)}"
NUITKA_CCACHE_FLAG="--disable-cache=ccache"
if command -v ccache >/dev/null 2>&1; then
  export CCACHE_DIR="${CCACHE_DIR:-$HOME/.cache/ccache}"
  mkdir -p "$CCACHE_DIR"
  NUITKA_CCACHE_FLAG=""
  echo "Using ccache at $CCACHE_DIR (jobs=$NUITKA_JOBS)"
else
  echo "ccache binary not found; passing --disable-cache=ccache to avoid offline/flaky nuitka.net downloads"
fi

# ==============================================================================
# STUDENT APP + DAEMON (.pkg + .pkg-wrapped .dmg)
# ==============================================================================
if [ "$BUILD_TARGET" = "all" ] || [ "$BUILD_TARGET" = "student" ]; then
  echo "=== [3/7] Compiling Student ExamProctor.app with Nuitka + PySide6 WebEngine ==="
  STAGE_ROOT="$WORK_DIR/pkg_root_student"
  APP_STAGE="$STAGE_ROOT/Applications/ExamProctor.app"
  DAEMON_STAGE="$WORK_DIR/daemon_dist"
  mkdir -p "$STAGE_ROOT/Applications" "$STAGE_ROOT/Library/LaunchDaemons"

  write_build_config "student" "Student"
  "$PYTHON_BIN" -m nuitka \
    --standalone \
    --assume-yes-for-downloads \
    ${NUITKA_CCACHE_FLAG:+$NUITKA_CCACHE_FLAG} \
    --lto=no \
    --jobs="$NUITKA_JOBS" \
    --macos-create-app-bundle \
    --macos-app-name="ExamProctor" \
    --macos-signed-app-name="in.universalai.examproctor" \
    --macos-app-icon="$ICON_DIR/ExamProctor.icns" \
    --enable-plugin=pyside6 \
    --include-qt-plugins=sensible,multimedia \
    --include-module=proctor_agent \
    --include-module=proctor_agent_posix \
    --include-module=web_shell \
    --include-module=logging_setup \
    --include-module=posix_daemon \
    --include-module=_build_config \
    --include-module=PySide6.QtWebChannel \
    --include-module=PySide6.QtNetwork \
    --include-module=PySide6.QtQuick \
    --include-module=PySide6.QtQuickWidgets \
    --include-module=PySide6.QtQml \
    --include-module=certifi \
    --include-package=psutil \
    --nofollow-import-to=unittest \
    --nofollow-import-to=pytest \
    --noinclude-data-files="*.debug.*" \
    --noinclude-data-files="*.debug.pak" \
    --noinclude-data-files="*.debug.bin" \
    --output-dir="$WORK_DIR/nuitka_student" \
    --output-filename="ExamProctor" \
    "$REPO_ROOT/client_agent/app_main.py"

  BUILT_APP="$(find "$WORK_DIR/nuitka_student" -maxdepth 2 -name "*.app" -type d | head -n1)"
  if [ -z "$BUILT_APP" ] || [ ! -d "$BUILT_APP" ]; then
    echo "::error::ExamProctor.app not produced by Nuitka"
    exit 1
  fi
  cp -R "$BUILT_APP" "$APP_STAGE"
  if [ ! -f "$APP_STAGE/Contents/MacOS/ExamProctor" ] && [ -f "$APP_STAGE/Contents/MacOS/app_main" ]; then
    mv "$APP_STAGE/Contents/MacOS/app_main" "$APP_STAGE/Contents/MacOS/ExamProctor"
  fi
  prune_locales "$APP_STAGE"
  mkdir -p "$APP_STAGE/Contents/Resources"
  cp -f "$ICON_DIR/ExamProctor.png" "$APP_STAGE/Contents/Resources/ExamProctor.png"
  cp -f "$ICON_DIR/ExamProctor.ico" "$APP_STAGE/Contents/Resources/ExamProctor.ico"

  echo "=== [4/7] Compiling examproctor-daemon (LaunchDaemon helper) ==="
  "$PYTHON_BIN" -m nuitka \
    --standalone \
    --assume-yes-for-downloads \
    ${NUITKA_CCACHE_FLAG:+$NUITKA_CCACHE_FLAG} \
    --lto=no \
    --jobs="$NUITKA_JOBS" \
    --include-module=logging_setup \
    --include-module=proctor_agent \
    --include-module=proctor_agent_posix \
    --include-module=certifi \
    --include-package=psutil \
    --nofollow-import-to=unittest \
    --nofollow-import-to=pytest \
    --noinclude-data-files="*.debug.*" \
    --output-dir="$DAEMON_STAGE" \
    --output-filename="examproctor-daemon" \
    "$REPO_ROOT/client_agent/posix_daemon.py"

  DAEMON_BIN="$DAEMON_STAGE/posix_daemon.dist/examproctor-daemon"
  if [ ! -f "$DAEMON_BIN" ]; then
    echo "::error::examproctor-daemon missing at $DAEMON_BIN"
    exit 1
  fi
  mkdir -p "$APP_STAGE/Contents/Helpers/daemon"
  cp -R "$DAEMON_STAGE/posix_daemon.dist/"* "$APP_STAGE/Contents/Helpers/daemon/"
  chmod +x "$APP_STAGE/Contents/Helpers/daemon/examproctor-daemon"

  echo "=== [5/7] Patching Student Info.plist, LaunchDaemon & signing ==="
  PLIST_PATH="$APP_STAGE/Contents/Info.plist"
  plist_set "$PLIST_PATH" "CFBundleExecutable" string "ExamProctor"
  plist_set "$PLIST_PATH" "CFBundleName" string "ExamProctor"
  plist_set "$PLIST_PATH" "CFBundleDisplayName" string "ExamProctor"
  plist_set "$PLIST_PATH" "CFBundleIdentifier" string "in.universalai.examproctor"
  plist_set "$PLIST_PATH" "CFBundleShortVersionString" string "$VERSION"
  plist_set "$PLIST_PATH" "CFBundleVersion" string "$VERSION"
  plist_set "$PLIST_PATH" "LSMinimumSystemVersion" string "12.0"
  plist_set "$PLIST_PATH" "NSHighResolutionCapable" bool "true"
  plist_set "$PLIST_PATH" "NSSupportsAutomaticGraphicsSwitching" bool "true"
  /usr/libexec/PlistBuddy -c "Delete :LSArchitecturePriority" "$PLIST_PATH" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :LSArchitecturePriority array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :LSArchitecturePriority:0 string ${ARCH}" "$PLIST_PATH"
  plist_set "$PLIST_PATH" "NSCameraUsageDescription" string "ExamProctor requires camera access for continuous identity proctoring during live exams."
  plist_set "$PLIST_PATH" "NSMicrophoneUsageDescription" string "ExamProctor monitors microphone audio during proctored sessions."
  plist_set "$PLIST_PATH" "NSScreenCaptureUsageDescription" string "ExamProctor checks active window overlays on macOS to maintain exam integrity."
  plist_set "$PLIST_PATH" "NSBluetoothAlwaysUsageDescription" string "ExamProctor checks Bluetooth headset state during proctored sessions."
  plist_set "$PLIST_PATH" "NSAppleEventsUsageDescription" string "ExamProctor requires permission to enforce single-window lockdown."
  plist_set "$PLIST_PATH" "NSLocalNetworkUsageDescription" string "ExamProctor connects to institutional examination servers on your LAN."
  /usr/libexec/PlistBuddy -c "Delete :CFBundleURLTypes" "$PLIST_PATH" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :CFBundleURLTypes array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleURLTypes:0 dict" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleURLTypes:0:CFBundleURLName string ExamProctor Protocol" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleURLTypes:0:CFBundleURLSchemes array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleURLTypes:0:CFBundleURLSchemes:0 string examproctor" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Delete :CFBundleDocumentTypes" "$PLIST_PATH" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0 dict" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0:CFBundleTypeName string ExamProctor Launch Token" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0:CFBundleTypeRole string Viewer" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0:LSHandlerRank string Owner" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0:CFBundleTypeExtensions array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0:CFBundleTypeExtensions:0 string examproctor" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes:0 string in.universalai.examproctor.launch" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Delete :UTExportedTypeDeclarations" "$PLIST_PATH" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0 dict" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeIdentifier string in.universalai.examproctor.launch" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeDescription string ExamProctor Launch File" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeConformsTo array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeConformsTo:0 string public.json" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeConformsTo:1 string public.data" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeTagSpecification dict" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeTagSpecification:public.filename-extension array" "$PLIST_PATH"
  /usr/libexec/PlistBuddy -c "Add :UTExportedTypeDeclarations:0:UTTypeTagSpecification:public.filename-extension:0 string examproctor" "$PLIST_PATH"

  [ -n "$(find "$APP_STAGE" -name "QtWebEngineProcess*" -print -quit)" ] || {
    echo "::error::QtWebEngineProcess missing inside ExamProctor.app!"
    exit 1
  }
  # Copy Qt permissions plugin (libqdarwinpermissionplugin.dylib) if present in PySide6 wheel,
  # because Nuitka's --include-qt-plugins does not whitelist the 'permissions' family yet.
  QT_PERM_SRC="$("$PYTHON_BIN" -c "import pathlib, PySide6; p = pathlib.Path(PySide6.__file__).resolve().parent / 'Qt' / 'plugins' / 'permissions'; print(p if p.is_dir() else '')" 2>/dev/null || true)"
  QT_PLUGINS_PARENT="$(find "$APP_STAGE" -type d \( -name "multimedia" -o -name "platforms" \) -print -quit | xargs -I{} dirname "{}" 2>/dev/null || true)"
  if [ -z "$QT_PLUGINS_PARENT" ] && [ -d "$APP_STAGE/Contents/PlugIns" ]; then
    QT_PLUGINS_PARENT="$APP_STAGE/Contents/PlugIns"
  fi
  if [ -n "$QT_PLUGINS_PARENT" ] && [ -n "$QT_PERM_SRC" ] && [ -d "$QT_PERM_SRC" ]; then
    QT_PLUGINS_DST="$QT_PLUGINS_PARENT/permissions"
    mkdir -p "$QT_PLUGINS_DST"
    cp -Rf "$QT_PERM_SRC/"* "$QT_PLUGINS_DST/" || true
    for dylib_f in "$QT_PLUGINS_DST"/*.dylib; do
      if [ -f "$dylib_f" ]; then
        for rp in "@executable_path" "@executable_path/PySide6/Qt/lib" "@executable_path/../Frameworks"; do
          install_name_tool -add_rpath "$rp" "$dylib_f" 2>/dev/null || true
        done
      fi
    done
    echo "Bundled Qt permissions plugins into $QT_PLUGINS_DST"
  elif [ -z "$(find "$APP_STAGE" -name "*permission*" -print -quit)" ]; then
    echo "Notice: PySide6 Qt/plugins/permissions not bundled; using native AVFoundation TCC fallback."
  fi

  cp "$REPO_ROOT/installer/macos/com.examproctor.daemon.plist" "$STAGE_ROOT/Library/LaunchDaemons/com.examproctor.daemon.plist"
  PKG_SCRIPTS="$WORK_DIR/pkg_scripts_student"
  mkdir -p "$PKG_SCRIPTS"
  cp "$REPO_ROOT/installer/macos/scripts/preinstall" "$PKG_SCRIPTS/preinstall"
  cp "$REPO_ROOT/installer/macos/scripts/postinstall" "$PKG_SCRIPTS/postinstall"
  chmod +x "$PKG_SCRIPTS/preinstall" "$PKG_SCRIPTS/postinstall"

  sign_app_inside_out "$APP_STAGE" "${CODESIGN_IDENTITY:-}"

  if [ "$ARCH" = "$HOST_ARCH" ]; then
    echo "Running Student & Daemon --self-check ..."
    "$APP_STAGE/Contents/MacOS/ExamProctor" --self-check
    "$APP_STAGE/Contents/Helpers/daemon/examproctor-daemon" --self-check
  fi
  verify_signed_app "$APP_STAGE"

  COMPONENT_PKG="$WORK_DIR/ExamProctor-component.pkg"
  FINAL_PKG="$OUT_DIR/ExamProctor-${VERSION}-${ARCH}.pkg"
  FINAL_DMG="$OUT_DIR/ExamProctor-${VERSION}-${ARCH}.dmg"

  pkgbuild \
    --root "$STAGE_ROOT" \
    --component-plist "$REPO_ROOT/installer/macos/component-student.plist" \
    --scripts "$PKG_SCRIPTS" \
    --identifier "in.universalai.examproctor" \
    --version "$VERSION" \
    --install-location "/" \
    "$COMPONENT_PKG"

  if [ -n "${INSTALLER_SIGN_IDENTITY:-}" ]; then
    productbuild --package "$COMPONENT_PKG" --sign "$INSTALLER_SIGN_IDENTITY" "$FINAL_PKG"
  else
    productbuild --package "$COMPONENT_PKG" "$FINAL_PKG"
  fi

  # Student DMG wraps ONLY the .pkg installer + instructions (prevent bypassing LaunchDaemon)
  DMG_STAGE="$WORK_DIR/dmg_stage_student"
  mkdir -p "$DMG_STAGE"
  cp "$FINAL_PKG" "$DMG_STAGE/"
  cat > "$DMG_STAGE/Install ExamProctor.txt" <<TXT
Double-click ExamProctor-${VERSION}-${ARCH}.pkg inside this disk image to install ExamProctor and its crash-recovery service.
On macOS Sequoia / Sonoma Gatekeeper warnings, click Done then open System Settings -> Privacy & Security -> Open Anyway (or Control-click the .pkg -> Open on older macOS).
TXT
  create_dmg_with_retry "ExamProctor $VERSION" "$DMG_STAGE" "$FINAL_DMG"
  [ -n "${CODESIGN_IDENTITY:-}" ] && codesign --force --timestamp --sign "$CODESIGN_IDENTITY" "$FINAL_DMG"
  notarize_and_staple "$FINAL_PKG"
  notarize_and_staple "$FINAL_DMG"
fi

# ==============================================================================
# FACULTY APP (.dmg + .pkg, zero exam lockdown / zero daemon)
# ==============================================================================
if [ "$BUILD_TARGET" = "all" ] || [ "$BUILD_TARGET" = "faculty" ]; then
  echo "=== [6/7] Compiling Faculty ExamProctor Faculty.app ==="
  FAC_STAGE="$WORK_DIR/pkg_root_faculty"
  FAC_APP="$FAC_STAGE/Applications/ExamProctor Faculty.app"
  mkdir -p "$FAC_STAGE/Applications"

  write_build_config "faculty" "Faculty"
  "$PYTHON_BIN" -m nuitka \
    --standalone \
    --assume-yes-for-downloads \
    ${NUITKA_CCACHE_FLAG:+$NUITKA_CCACHE_FLAG} \
    --lto=no \
    --jobs="$NUITKA_JOBS" \
    --macos-create-app-bundle \
    --macos-app-name="ExamProctor Faculty" \
    --macos-signed-app-name="in.universalai.examproctor.faculty" \
    --macos-app-icon="$ICON_DIR/ExamProctor.icns" \
    --enable-plugin=pyside6 \
    --include-qt-plugins=sensible \
    --include-module=web_shell \
    --include-module=logging_setup \
    --include-module=_build_config \
    --include-module=PySide6.QtWebChannel \
    --include-module=PySide6.QtNetwork \
    --include-module=PySide6.QtQuick \
    --include-module=PySide6.QtQuickWidgets \
    --include-module=PySide6.QtQml \
    --include-module=certifi \
    --include-package=psutil \
    --nofollow-import-to=unittest \
    --nofollow-import-to=pytest \
    --noinclude-data-files="*.debug.*" \
    --noinclude-data-files="*.debug.pak" \
    --noinclude-data-files="*.debug.bin" \
    --output-dir="$WORK_DIR/nuitka_faculty" \
    --output-filename="ExamProctor Faculty" \
    "$REPO_ROOT/client_agent/app_main.py"

  BUILT_FAC="$(find "$WORK_DIR/nuitka_faculty" -maxdepth 2 -name "*.app" -type d | head -n1)"
  if [ -z "$BUILT_FAC" ] || [ ! -d "$BUILT_FAC" ]; then
    echo "::error::ExamProctor Faculty.app not produced by Nuitka"
    exit 1
  fi
  cp -R "$BUILT_FAC" "$FAC_APP"
  if [ ! -f "$FAC_APP/Contents/MacOS/ExamProctor Faculty" ] && [ -f "$FAC_APP/Contents/MacOS/app_main" ]; then
    mv "$FAC_APP/Contents/MacOS/app_main" "$FAC_APP/Contents/MacOS/ExamProctor Faculty"
  fi
  prune_locales "$FAC_APP"
  mkdir -p "$FAC_APP/Contents/Resources"
  cp -f "$ICON_DIR/ExamProctor.png" "$FAC_APP/Contents/Resources/ExamProctor.png"
  cp -f "$ICON_DIR/ExamProctor.ico" "$FAC_APP/Contents/Resources/ExamProctor.ico"

  FPLIST="$FAC_APP/Contents/Info.plist"
  plist_set "$FPLIST" "CFBundleExecutable" string "ExamProctor Faculty"
  plist_set "$FPLIST" "CFBundleName" string "ExamProctor Faculty"
  plist_set "$FPLIST" "CFBundleDisplayName" string "ExamProctor Faculty"
  plist_set "$FPLIST" "CFBundleIdentifier" string "in.universalai.examproctor.faculty"
  plist_set "$FPLIST" "CFBundleShortVersionString" string "$VERSION"
  plist_set "$FPLIST" "CFBundleVersion" string "$VERSION"
  plist_set "$FPLIST" "LSMinimumSystemVersion" string "12.0"
  plist_set "$FPLIST" "NSHighResolutionCapable" bool "true"
  plist_set "$FPLIST" "NSSupportsAutomaticGraphicsSwitching" bool "true"
  /usr/libexec/PlistBuddy -c "Delete :LSArchitecturePriority" "$FPLIST" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :LSArchitecturePriority array" "$FPLIST"
  /usr/libexec/PlistBuddy -c "Add :LSArchitecturePriority:0 string ${ARCH}" "$FPLIST"
  plist_set "$FPLIST" "NSLocalNetworkUsageDescription" string "ExamProctor Faculty connects to institutional examination servers on your LAN."

  [ -n "$(find "$FAC_APP" -name "QtWebEngineProcess*" -print -quit)" ] || {
    echo "::error::QtWebEngineProcess missing inside ExamProctor Faculty.app!"
    exit 1
  }

  FAC_SCRIPTS="$WORK_DIR/pkg_scripts_faculty"
  mkdir -p "$FAC_SCRIPTS"
  cp "$REPO_ROOT/installer/macos/scripts/faculty-postinstall" "$FAC_SCRIPTS/postinstall"
  chmod +x "$FAC_SCRIPTS/postinstall"

  FACULTY_ENTITLEMENTS="$REPO_ROOT/installer/macos/entitlements-faculty.plist"
  [ -f "$FACULTY_ENTITLEMENTS" ] || FACULTY_ENTITLEMENTS="$ENTITLEMENTS"
  sign_app_inside_out "$FAC_APP" "${CODESIGN_IDENTITY:-}" "$FACULTY_ENTITLEMENTS"

  if [ "$ARCH" = "$HOST_ARCH" ]; then
    echo "Running Faculty --self-check ..."
    "$FAC_APP/Contents/MacOS/ExamProctor Faculty" --faculty --self-check
  fi
  verify_signed_app "$FAC_APP"

  FAC_COMP_PKG="$WORK_DIR/ExamProctorFaculty-component.pkg"
  FAC_PKG="$OUT_DIR/ExamProctorFaculty-${VERSION}-${ARCH}.pkg"
  FAC_DMG="$OUT_DIR/ExamProctorFaculty-${VERSION}-${ARCH}.dmg"

  pkgbuild \
    --root "$FAC_STAGE" \
    --component-plist "$REPO_ROOT/installer/macos/component-faculty.plist" \
    --scripts "$FAC_SCRIPTS" \
    --identifier "in.universalai.examproctor.faculty" \
    --version "$VERSION" \
    --install-location "/" \
    "$FAC_COMP_PKG"

  if [ -n "${INSTALLER_SIGN_IDENTITY:-}" ]; then
    productbuild --package "$FAC_COMP_PKG" --sign "$INSTALLER_SIGN_IDENTITY" "$FAC_PKG"
  else
    productbuild --package "$FAC_COMP_PKG" "$FAC_PKG"
  fi

  FAC_DMG_STAGE="$WORK_DIR/dmg_stage_faculty"
  mkdir -p "$FAC_DMG_STAGE"
  cp -R "$FAC_APP" "$FAC_DMG_STAGE/"
  ln -sf /Applications "$FAC_DMG_STAGE/Applications"
  create_dmg_with_retry "ExamProctor Faculty $VERSION" "$FAC_DMG_STAGE" "$FAC_DMG"
  [ -n "${CODESIGN_IDENTITY:-}" ] && codesign --force --timestamp --sign "$CODESIGN_IDENTITY" "$FAC_DMG"
  notarize_and_staple "$FAC_PKG"
  notarize_and_staple "$FAC_DMG"
fi

echo "=== [7/7] SUCCESS! macOS artifacts ready in $OUT_DIR ==="
ls -lh "$OUT_DIR"
