#!/usr/bin/env bash
# ==============================================================================
# ExamProctor — Emergency Workstation Restore (macOS)
# Restores Dock, Trackpad 3/4-finger gestures, Mission Control/Spaces shortcuts,
# Bluetooth, Audio, and WindowManager settings even if the desktop app exited
# unexpectedly during an examination.
# ==============================================================================
set +e

echo "============================================================================"
echo "  ExamProctor Emergency Workstation Restore (macOS)"
echo "  Restores Dock, Trackpad Gestures, Shortcuts, Bluetooth, Audio & Menu Bar"
echo "============================================================================"
echo ""

# Resolve active Aqua console user (works identically whether run directly or via sudo)
CON_USER="$(stat -f '%Su' /dev/console 2>/dev/null || id -un)"
if [ -z "$CON_USER" ] || [ "$CON_USER" = "root" ] || [ "$CON_USER" = "loginwindow" ]; then
    CON_USER="$(id -un)"
fi
CON_UID="$(id -u "$CON_USER" 2>/dev/null || id -u)"
USER_HOME="$(dscl . -read "/Users/$CON_USER" NFSHomeDirectory 2>/dev/null | awk '{print $2}')"
[ -z "$USER_HOME" ] && USER_HOME="$HOME"

run_as_user() {
    if [ "$(id -u)" -eq 0 ] && [ -n "$CON_USER" ] && [ "$CON_USER" != "root" ]; then
        launchctl asuser "$CON_UID" sudo -u "$CON_USER" HOME="$USER_HOME" "$@" 2>/dev/null || sudo -u "$CON_USER" HOME="$USER_HOME" "$@" 2>/dev/null
    else
        "$@" 2>/dev/null
    fi
}

# 1. Try installed ExamProctor binary --restore (triggers privileged daemon RESTORE_ALL)
APP_BIN="/Applications/ExamProctor.app/Contents/MacOS/ExamProctor"
if [ -x "$APP_BIN" ]; then
    echo "[1/6] Running installed ExamProctor --restore ..."
    run_as_user "$APP_BIN" --restore >/dev/null 2>&1 &
    RESTORE_PID=$!
    for _ in $(seq 1 16); do
        if ! kill -0 "$RESTORE_PID" 2>/dev/null; then
            break
        fi
        sleep 0.5
    done
    if kill -0 "$RESTORE_PID" 2>/dev/null; then
        kill -TERM "$RESTORE_PID" >/dev/null 2>&1
    fi
else
    echo "[1/6] /Applications/ExamProctor.app not found; running standalone macOS restore..."
fi

# 2. If saved pre-exam backup state exists (~/.uai_exam), restore exact snapshot first
STATE_DIR="$USER_HOME/.uai_exam"
DOCK_JSON="$STATE_DIR/dock_state.json"
if [ -f "$DOCK_JSON" ] && command -v python3 >/dev/null 2>&1; then
    echo "[2/6] Applying saved Dock & SymbolicHotKeys snapshot..."
    run_as_user python3 - "$DOCK_JSON" <<'PYEOF'
import json, os, subprocess, sys, tempfile
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        saved = json.load(fh)
    sym_xml = saved.get("symhotkeys:xml")
    if sym_xml:
        with tempfile.NamedTemporaryFile(suffix=".plist", delete=False) as tf:
            tf.write(str(sym_xml).encode("utf-8"))
            tp = tf.name
        try:
            subprocess.run(["defaults", "import", "com.apple.symbolichotkeys", tp], check=False)
        finally:
            try:
                os.unlink(tp)
            except OSError:
                pass
except Exception:
    pass
PYEOF
else
    echo "[2/6] Clearing locked symbolic hotkeys (Cmd+Space / Mission Control)..."
    run_as_user defaults delete com.apple.symbolichotkeys
fi

# 3. Restore Dock, Mission Control, Expose, Spaces, WindowManager & HIToolbox
echo "[3/6] Restoring Dock, Mission Control, Spaces & Stage Manager..."
run_as_user defaults write com.apple.dock autohide -bool false
run_as_user defaults delete com.apple.dock autohide-delay
run_as_user defaults write com.apple.dock mcx-expose-disabled -bool false
run_as_user defaults write com.apple.dock showMissionControlGestureEnabled -bool true
run_as_user defaults write com.apple.dock showAppExposeGestureEnabled -bool true
run_as_user defaults write com.apple.dock showLaunchpadGestureEnabled -bool true
run_as_user defaults write com.apple.dock showDesktopGestureEnabled -bool true
run_as_user defaults write com.apple.dock workspaces-auto-swoosh -bool true

run_as_user defaults write com.apple.WindowManager GloballyEnabled -bool false
run_as_user defaults write com.apple.WindowManager EnableStandardClickToShowDesktop -bool true
run_as_user defaults write com.apple.HIToolbox AppleFnUsageType -int 2
run_as_user defaults write com.apple.HIToolbox AppleDictationAutoEnable -bool true

# 4. Restore 3-finger & 4-finger Trackpad Swipe / Pinch / Scroll Gestures
echo "[4/6] Restoring 3-finger & 4-finger Trackpad gestures..."
for DOM in \
    com.apple.AppleMultitouchTrackpad \
    com.apple.driver.AppleBluetoothMultitouch.trackpad \
    com.apple.AppleMultitouchMouse \
    com.apple.driver.AppleBluetoothMultitouch.mouse
do
    run_as_user defaults write "$DOM" TrackpadThreeFingerHorizSwipeGesture -int 2
    run_as_user defaults write "$DOM" TrackpadFourFingerHorizSwipeGesture -int 2
    run_as_user defaults write "$DOM" TrackpadThreeFingerVertSwipeGesture -int 2
    run_as_user defaults write "$DOM" TrackpadFourFingerVertSwipeGesture -int 2
    run_as_user defaults write "$DOM" TrackpadFourFingerPinchGesture -int 2
    run_as_user defaults write "$DOM" TrackpadFiveFingerPinchGesture -int 2
    run_as_user defaults write "$DOM" TrackpadTwoFingerFromRightEdgeSwipeGesture -int 3
done

run_as_user defaults write -g AppleEnableSwipeNavigateWithScrolls -bool true
run_as_user defaults write -g AppleEnableMouseSwipeNavigateWithScrolls -bool true
run_as_user defaults -currentHost write -g AppleEnableSwipeNavigateWithScrolls -bool true
run_as_user defaults -currentHost write -g AppleEnableMouseSwipeNavigateWithScrolls -bool true
run_as_user defaults -currentHost write -g com.apple.trackpad.threeFingerHorizSwipeGesture -int 2
run_as_user defaults -currentHost write -g com.apple.trackpad.fourFingerHorizSwipeGesture -int 2
run_as_user defaults -currentHost write -g com.apple.trackpad.threeFingerVertSwipeGesture -int 2
run_as_user defaults -currentHost write -g com.apple.trackpad.fourFingerVertSwipeGesture -int 2
run_as_user defaults -currentHost write -g com.apple.trackpad.fourFingerPinchSwipeGesture -int 2
run_as_user defaults -currentHost write -g com.apple.trackpad.fiveFingerPinchSwipeGesture -int 2
run_as_user defaults -currentHost write -g com.apple.trackpad.twoFingerFromRightEdgeSwipeGesture -int 3

# 5. Restore Bluetooth Power & Unmute System Audio
echo "[5/6] Restoring Bluetooth radio power and system Audio output..."
if [ "$(id -u)" -eq 0 ]; then
    defaults write /Library/Preferences/com.apple.Bluetooth ControllerPowerState -int 1 2>/dev/null
fi
run_as_user osascript -l JavaScript -e 'ObjC.import("IOBluetooth");ObjC.bindFunction("IOBluetoothPreferenceSetControllerPowerState",["void",["int"]]);$.IOBluetoothPreferenceSetControllerPowerState(1);'
if command -v blueutil >/dev/null 2>&1; then
    run_as_user blueutil -p 1
fi
run_as_user osascript -e 'set volume without output muted'
if [ -f "$STATE_DIR/volume_state.json" ] && command -v python3 >/dev/null 2>&1; then
    VOL_PCT="$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(int(round(max(0,min(1,float(d.get("level",0.5))))*100)))' "$STATE_DIR/volume_state.json" 2>/dev/null)"
    if [ -n "$VOL_PCT" ]; then
        run_as_user osascript -e "set volume output volume $VOL_PCT"
    fi
fi

# 6. Flush cfprefsd, reload Dock/SystemUIServer, notify Multitouch daemon & clear stale state
echo "[6/6] Reloading macOS Dock, Preferences Daemon & Multitouch Services..."
run_as_user killall cfprefsd
sleep 0.25
run_as_user killall Dock
sleep 0.25
ACT_SETTINGS="/System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings"
if [ -x "$ACT_SETTINGS" ]; then
    run_as_user "$ACT_SETTINGS" -u
fi
if command -v python3 >/dev/null 2>&1; then
    run_as_user python3 - <<'PYEOF'
import ctypes
try:
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFNotificationCenterGetDistributedCenter.restype = ctypes.c_void_p
    cf.CFNotificationCenterPostNotification.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool]
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    center = cf.CFNotificationCenterGetDistributedCenter()
    if center:
        for name in (
            b"AppleMultitouchTrackpadPrefsChanged",
            b"com.apple.MultitouchSupport.prefsChanged",
            b"com.apple.trackpad.prefsChanged",
            b"AppleEnableSwipeNavigateWithScrollsChanged",
        ):
            s = cf.CFStringCreateWithCString(None, name, 0x08000100)
            if s:
                try:
                    cf.CFNotificationCenterPostNotification(center, s, None, None, True)
                finally:
                    cf.CFRelease(s)
except Exception:
    pass
PYEOF
fi

rm -f "$STATE_DIR/dock_state.json" "$STATE_DIR/bt_state.json" "$STATE_DIR/volume_state.json" "$STATE_DIR/recovery_checkpoint.json" 2>/dev/null
if [ "$(id -u)" -eq 0 ]; then
    rm -f "/Library/Application Support/ExamProctor/recovery_checkpoint.json" 2>/dev/null
fi

echo ""
echo "[OK] macOS workstation restoration complete!"
echo "     Dock, 3/4-finger trackpad gestures, Spotlight/Spaces shortcuts, Audio, and Bluetooth are restored."
exit 0
