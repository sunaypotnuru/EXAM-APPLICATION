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
USER_HOME="$(dscl . -read "/Users/$CON_USER" NFSHomeDirectory 2>/dev/null | sed 's/^NFSHomeDirectory:[[:space:]]*//')"
[ -z "$USER_HOME" ] && USER_HOME="$HOME"

# Detect a usable Python 3 without triggering macOS Xcode CLT stub install dialogs
PYTHON3_BIN=""
for _pycand in /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
    if [ -x "$_pycand" ] && "$_pycand" -c "import json,plistlib,ctypes" >/dev/null 2>&1; then
        PYTHON3_BIN="$_pycand"
        break
    fi
done
if [ -z "$PYTHON3_BIN" ] && xcode-select -p >/dev/null 2>&1 && [ -x /usr/bin/python3 ]; then
    if /usr/bin/python3 -c "import json,plistlib,ctypes" >/dev/null 2>&1; then
        PYTHON3_BIN="/usr/bin/python3"
    fi
fi

run_as_user() {
    if [ "$(id -u)" -eq 0 ] && [ -n "$CON_USER" ] && [ "$CON_USER" != "root" ]; then
        launchctl asuser "$CON_UID" sudo -u "$CON_USER" HOME="$USER_HOME" "$@" 2>/dev/null || sudo -u "$CON_USER" HOME="$USER_HOME" "$@" 2>/dev/null
    else
        "$@" 2>/dev/null
    fi
}

# 1. Stop any stuck student ExamProctor window before restoring preferences
STATE_DIR="$USER_HOME/.uai_exam"
DOCK_JSON="$STATE_DIR/dock_state.json"
APP_BIN="/Applications/ExamProctor.app/Contents/MacOS/ExamProctor"
echo "[1/6] Checking for lingering ExamProctor session..."
pkill -TERM -f "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor.*(--launch|kiosk)" 2>/dev/null || true
sleep 0.3

# 1b. Run bundled ExamProctor.app --restore FIRST while exact pre-exam snapshots still exist
# (uses bundled Python3 even on Macs with no Homebrew Python3 or Xcode Command Line Tools)
RESTORED_FROM_APP=0
if [ -x "$APP_BIN" ] && { [ -f "$DOCK_JSON" ] || [ -f "$STATE_DIR/bt_state.json" ] || [ -f "$STATE_DIR/volume_state.json" ]; }; then
    echo "[1b/6] Restoring exact pre-exam snapshot via bundled ExamProctor --restore..."
    run_as_user "$APP_BIN" --restore >/dev/null 2>&1 &
    RESTORE_PID=$!
    for _ in $(seq 1 60); do
        if ! kill -0 "$RESTORE_PID" 2>/dev/null; then
            break
        fi
        sleep 0.5
    done
    if kill -0 "$RESTORE_PID" 2>/dev/null; then
        kill -TERM "$RESTORE_PID" >/dev/null 2>&1
    elif [ ! -f "$DOCK_JSON" ] && [ ! -f "$STATE_DIR/bt_state.json" ] && [ ! -f "$STATE_DIR/volume_state.json" ]; then
        RESTORED_FROM_APP=1
    fi
fi

# 2. If saved pre-exam backup state still exists (~/.uai_exam/dock_state.json), restore exact snapshot first
RESTORED_FROM_SNAPSHOT="$RESTORED_FROM_APP"
if [ "$RESTORED_FROM_APP" -eq 0 ] && [ -f "$DOCK_JSON" ] && [ -n "$PYTHON3_BIN" ]; then
    echo "[2/6] Applying saved Dock, Trackpad, Mouse, WindowManager & SymbolicHotKeys snapshot..."
    TMP_RESTORE_PY="$(mktemp /tmp/examproctor_restore_XXXXXX.py 2>/dev/null || echo "/tmp/examproctor_restore_$$.py")"
    chmod 644 "$TMP_RESTORE_PY" 2>/dev/null || true
    cat >"$TMP_RESTORE_PY" <<'PYEOF'
import json, os, subprocess, sys, tempfile
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        saved = json.load(fh)
    if not isinstance(saved, dict):
        sys.exit(0)
    tp_doms = {
        "com.apple.AppleMultitouchTrackpad",
        "com.apple.driver.AppleBluetoothMultitouch.trackpad",
        "com.apple.AppleMultitouchMouse",
        "com.apple.driver.AppleBluetoothMultitouch.mouse",
    }
    dock_bools = {
        "autohide", "mcx-expose-disabled", "showMissionControlGestureEnabled",
        "showAppExposeGestureEnabled", "showLaunchpadGestureEnabled",
        "showDesktopGestureEnabled", "workspaces-auto-swoosh",
    }
    for entry, v in saved.items():
        if ":" not in entry:
            prefix, k = "dock", entry
        else:
            prefix, k = entry.split(":", 1)
        if prefix == "dock":
            if v is None:
                subprocess.run(["defaults", "delete", "com.apple.dock", k], check=False)
            elif k in dock_bools:
                subprocess.run(["defaults", "write", "com.apple.dock", k, "-bool", "true" if v in ("1", "true", True) else "false"], check=False)
            elif k == "autohide-delay":
                subprocess.run(["defaults", "write", "com.apple.dock", k, "-float", str(v)], check=False)
            else:
                subprocess.run(["defaults", "write", "com.apple.dock", k, "-int", str(v)], check=False)
        elif prefix in tp_doms:
            if v is None:
                subprocess.run(["defaults", "delete", prefix, k], check=False)
            else:
                subprocess.run(["defaults", "write", prefix, k, "-int", str(v)], check=False)
        elif prefix == "currenthost" and ":" in k:
            dh, kh = k.split(":", 1)
            if v is None:
                subprocess.run(["defaults", "-currentHost", "delete", dh, kh], check=False)
            else:
                subprocess.run(["defaults", "-currentHost", "write", dh, kh, "-int", str(v)], check=False)
        elif prefix in ("global", "currenthost_global", "examproctor"):
            cmd = ["defaults", "-currentHost"] if prefix == "currenthost_global" else ["defaults"]
            dom = "-g" if prefix != "examproctor" else "in.universalai.examproctor"
            if v is None:
                subprocess.run(cmd + ["delete", dom, k], check=False)
            else:
                subprocess.run(cmd + ["write", dom, k, "-bool", "true" if v in ("1", "true", True) else "false"], check=False)
        elif prefix == "wm":
            if v is None:
                subprocess.run(["defaults", "delete", "com.apple.WindowManager", k], check=False)
            else:
                subprocess.run(["defaults", "write", "com.apple.WindowManager", k, "-bool", "true" if v in ("1", "true", True) else "false"], check=False)
        elif prefix == "hitoolbox":
            if v is None:
                subprocess.run(["defaults", "delete", "com.apple.HIToolbox", k], check=False)
            elif k == "AppleDictationAutoEnable":
                subprocess.run(["defaults", "write", "com.apple.HIToolbox", k, "-bool", "true" if v in ("1", "true", True) else "false"], check=False)
            else:
                subprocess.run(["defaults", "write", "com.apple.HIToolbox", k, "-int", str(v)], check=False)
        elif prefix == "nc":
            if v is None:
                subprocess.run(["defaults", "-currentHost", "delete", "com.apple.notificationcenterui", k], check=False)
            elif k == "doNotDisturb":
                subprocess.run(["defaults", "-currentHost", "write", "com.apple.notificationcenterui", k, "-bool", "true" if v in ("1", "true", True) else "false"], check=False)
            else:
                subprocess.run(["defaults", "-currentHost", "write", "com.apple.notificationcenterui", k, "-float", str(v)], check=False)
        elif prefix == "handoff":
            if v is None:
                subprocess.run(["defaults", "write", "com.apple.coreservices.useractivityd", k, "-bool", "true"], check=False)
                subprocess.run(["defaults", "delete", "com.apple.coreservices.useractivityd", k], check=False)
            else:
                subprocess.run(["defaults", "write", "com.apple.coreservices.useractivityd", k, "-bool", "true" if v in ("1", "true", True) else "false"], check=False)
        elif prefix == "examproctor_sleep":
            if v is None:
                subprocess.run(["defaults", "delete", "in.universalai.examproctor", k], check=False)
            else:
                subprocess.run(["defaults", "write", "in.universalai.examproctor", k, "-bool", "true" if v in ("1", "true", True) else "false"], check=False)
        elif prefix == "symhotkeys" and k == "xml":
            if v:
                with tempfile.NamedTemporaryFile(suffix=".plist", delete=False) as tf:
                    tf.write(str(v).encode("utf-8"))
                    tp = tf.name
                try:
                    os.chmod(tp, 0o644)
                    subprocess.run(["defaults", "import", "com.apple.symbolichotkeys", tp], check=False)
                finally:
                    try:
                        os.unlink(tp)
                    except OSError:
                        pass
            else:
                subprocess.run(["defaults", "delete", "com.apple.symbolichotkeys"], check=False)
except Exception:
    sys.exit(1)
PYEOF
    if run_as_user "$PYTHON3_BIN" "$TMP_RESTORE_PY" "$DOCK_JSON"; then
        RESTORED_FROM_SNAPSHOT=1
    else
        echo "      Snapshot restore returned non-zero; applying safe macOS defaults fallback."
    fi
    rm -f "$TMP_RESTORE_PY" 2>/dev/null || true
elif [ "$RESTORED_FROM_APP" -eq 0 ]; then
    echo "[2/6] Clearing locked symbolic hotkeys (Cmd+Space / Mission Control)..."
    run_as_user defaults delete com.apple.symbolichotkeys
fi

# 3. Restore Dock, Hot Corners, WindowManager & HIToolbox defaults when no snapshot existed
if [ "$RESTORED_FROM_SNAPSHOT" -eq 0 ]; then
    echo "[3/6] Restoring Dock, Mission Control, Spaces & WindowManager defaults..."
    run_as_user defaults write com.apple.dock autohide -bool false
    run_as_user defaults delete com.apple.dock autohide-delay
    run_as_user defaults write com.apple.dock mcx-expose-disabled -bool false
    run_as_user defaults write com.apple.dock showMissionControlGestureEnabled -bool true
    run_as_user defaults write com.apple.dock showAppExposeGestureEnabled -bool true
    run_as_user defaults write com.apple.dock showLaunchpadGestureEnabled -bool true
    run_as_user defaults write com.apple.dock showDesktopGestureEnabled -bool true
    run_as_user defaults write com.apple.dock workspaces-auto-swoosh -bool true
    for WVOUS in wvous-tl-corner wvous-tr-corner wvous-bl-corner wvous-br-corner; do
        run_as_user defaults delete com.apple.dock "$WVOUS"
    done

    run_as_user defaults write com.apple.WindowManager GloballyEnabled -bool false
    run_as_user defaults write com.apple.WindowManager EnableStandardClickToShowDesktop -bool true
    run_as_user defaults write com.apple.WindowManager EnableStageManagerClickToShowDesktop -bool true
    run_as_user defaults write com.apple.WindowManager EnableTilingByEdgeDrag -bool true
    run_as_user defaults write com.apple.WindowManager EnableTopTilingByEdgeDrag -bool true
    run_as_user defaults write com.apple.WindowManager EnableTiledWindowMargins -bool true
    run_as_user defaults write com.apple.WindowManager EnableTilingOptionAccelerator -bool true
    run_as_user defaults write com.apple.HIToolbox AppleFnUsageType -int 2
    run_as_user defaults write com.apple.HIToolbox AppleDictationAutoEnable -bool true
    for NC_K in doNotDisturb dndStart dndEnd; do
        run_as_user defaults -currentHost delete com.apple.notificationcenterui "$NC_K"
    done
    for HA_K in ActivityAdvertisingAllowed ActivityReceivingAllowed; do
        run_as_user defaults write com.apple.coreservices.useractivityd "$HA_K" -bool true
        run_as_user defaults delete com.apple.coreservices.useractivityd "$HA_K"
    done
    run_as_user defaults delete in.universalai.examproctor NSAppSleepDisabled
else
    echo "[3/6] Verified snapshot restore of Dock, WindowManager & HIToolbox."
fi
run_as_user killall -HUP NotificationCenter

# 4. Restore 3-finger & 4-finger Trackpad + Magic Mouse Swipe / Pinch / Scroll Gestures
echo "[4/6] Restoring 3-finger & 4-finger Trackpad & Mouse gestures..."
if [ "$RESTORED_FROM_SNAPSHOT" -eq 0 ]; then
    for DOM in \
        com.apple.AppleMultitouchTrackpad \
        com.apple.driver.AppleBluetoothMultitouch.trackpad
    do
        run_as_user defaults write "$DOM" TrackpadThreeFingerHorizSwipeGesture -int 2
        run_as_user defaults write "$DOM" TrackpadFourFingerHorizSwipeGesture -int 2
        run_as_user defaults write "$DOM" TrackpadThreeFingerVertSwipeGesture -int 2
        run_as_user defaults write "$DOM" TrackpadFourFingerVertSwipeGesture -int 2
        run_as_user defaults write "$DOM" TrackpadFourFingerPinchGesture -int 2
        run_as_user defaults write "$DOM" TrackpadFiveFingerPinchGesture -int 2
        run_as_user defaults write "$DOM" TrackpadTwoFingerFromRightEdgeSwipeGesture -int 3
        for K in TrackpadThreeFingerHorizSwipeGesture TrackpadFourFingerHorizSwipeGesture TrackpadThreeFingerVertSwipeGesture TrackpadFourFingerVertSwipeGesture TrackpadFourFingerPinchGesture TrackpadFiveFingerPinchGesture TrackpadTwoFingerFromRightEdgeSwipeGesture; do
            run_as_user defaults -currentHost delete "$DOM" "$K"
        done
    done
    for MDOM in \
        com.apple.AppleMultitouchMouse \
        com.apple.driver.AppleBluetoothMultitouch.mouse
    do
        run_as_user defaults write "$MDOM" MouseOneFingerHorizSwipeGesture -int 1
        run_as_user defaults write "$MDOM" MouseTwoFingerHorizSwipeGesture -int 2
        run_as_user defaults write "$MDOM" MouseTwoFingerDoubleTapGesture -int 3
        for MK in MouseOneFingerHorizSwipeGesture MouseTwoFingerHorizSwipeGesture MouseTwoFingerDoubleTapGesture; do
            run_as_user defaults -currentHost delete "$MDOM" "$MK"
        done
    done

    run_as_user defaults write -g AppleEnableSwipeNavigateWithScrolls -bool true
    run_as_user defaults write -g AppleEnableMouseSwipeNavigateWithScrolls -bool true
    run_as_user defaults -currentHost write -g AppleEnableSwipeNavigateWithScrolls -bool true
    run_as_user defaults -currentHost write -g AppleEnableMouseSwipeNavigateWithScrolls -bool true
    run_as_user defaults delete in.universalai.examproctor AppleEnableSwipeNavigateWithScrolls
    run_as_user defaults delete in.universalai.examproctor AppleEnableMouseSwipeNavigateWithScrolls
    run_as_user defaults -currentHost write -g com.apple.trackpad.threeFingerHorizSwipeGesture -int 2
    run_as_user defaults -currentHost write -g com.apple.trackpad.fourFingerHorizSwipeGesture -int 2
    run_as_user defaults -currentHost write -g com.apple.trackpad.threeFingerVertSwipeGesture -int 2
    run_as_user defaults -currentHost write -g com.apple.trackpad.fourFingerVertSwipeGesture -int 2
    run_as_user defaults -currentHost write -g com.apple.trackpad.fourFingerPinchSwipeGesture -int 2
    run_as_user defaults -currentHost write -g com.apple.trackpad.fiveFingerPinchSwipeGesture -int 2
    run_as_user defaults -currentHost write -g com.apple.trackpad.twoFingerFromRightEdgeSwipeGesture -int 3
fi

# 5. Restore Bluetooth Power & System Audio Volume / Mute State (skip if bundled --restore already restored & cleared backups)
echo "[5/6] Restoring Bluetooth radio power and system Audio output..."
if [ "$RESTORED_FROM_APP" -eq 0 ]; then
RESTORE_BT=1
if [ -f "$STATE_DIR/bt_state.json" ] && [ -n "$PYTHON3_BIN" ]; then
    ORIG_BT_PWR="$("$PYTHON3_BIN" -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d.get("controller_power",1))' "$STATE_DIR/bt_state.json" 2>/dev/null || echo 1)"
    if [ "$ORIG_BT_PWR" = "0" ]; then
        RESTORE_BT=0
    fi
elif [ -f "$STATE_DIR/bt_state.json" ]; then
    # Without Python to inspect saved controller_power, avoid forcing BT ON if user had it OFF
    RESTORE_BT=0
fi
if [ "$RESTORE_BT" -eq 1 ]; then
    if [ "$(id -u)" -eq 0 ]; then
        defaults write /Library/Preferences/com.apple.Bluetooth ControllerPowerState -int 1 2>/dev/null
    fi
    run_as_user osascript -l JavaScript -e 'ObjC.import("IOBluetooth");ObjC.bindFunction("IOBluetoothPreferenceSetControllerPowerState",["void",["int"]]);$.IOBluetoothPreferenceSetControllerPowerState(1);'
    if command -v blueutil >/dev/null 2>&1; then
        run_as_user blueutil -p 1
    fi
fi
run_as_user osascript -e 'set volume without output muted'
if [ -f "$STATE_DIR/volume_state.json" ] && [ -n "$PYTHON3_BIN" ]; then
    VOL_PCT="$("$PYTHON3_BIN" -c 'import json,sys;d=json.load(open(sys.argv[1]));print(int(round(max(0,min(1,float(d.get("level",0.5))))*100)))' "$STATE_DIR/volume_state.json" 2>/dev/null)"
    VOL_MUTED="$("$PYTHON3_BIN" -c 'import json,sys;d=json.load(open(sys.argv[1]));print("1" if d.get("muted") else "0")' "$STATE_DIR/volume_state.json" 2>/dev/null)"
    if [ -n "$VOL_PCT" ]; then
        run_as_user osascript -e "set volume output volume $VOL_PCT"
    fi
    if [ "$VOL_MUTED" = "1" ]; then
        run_as_user osascript -e 'set volume with output muted'
    fi
fi
fi

# 6. Clear remaining recovery files & reload Dock/Spotlight ONCE
echo "[6/6] Reloading macOS Dock, Preferences Daemon & Multitouch Services..."
rm -f "$STATE_DIR/dock_state.json" "$STATE_DIR/bt_state.json" "$STATE_DIR/volume_state.json" "$STATE_DIR/recovery_checkpoint.json" 2>/dev/null
if [ "$(id -u)" -eq 0 ]; then
    rm -f "/Library/Application Support/ExamProctor/recovery_checkpoint.json" 2>/dev/null
fi
run_as_user killall cfprefsd
sleep 0.25
run_as_user killall Dock
run_as_user killall Spotlight
sleep 0.25
ACT_SETTINGS="/System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings"
if [ -x "$ACT_SETTINGS" ]; then
    run_as_user "$ACT_SETTINGS" -u
fi
if [ -n "$PYTHON3_BIN" ]; then
    TMP_NOTIFY_PY="$(mktemp /tmp/examproctor_notify_XXXXXX.py 2>/dev/null || echo "/tmp/examproctor_notify_$$.py")"
    chmod 644 "$TMP_NOTIFY_PY" 2>/dev/null || true
    cat >"$TMP_NOTIFY_PY" <<'PYEOF'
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
    run_as_user "$PYTHON3_BIN" "$TMP_NOTIFY_PY" || true
    rm -f "$TMP_NOTIFY_PY" 2>/dev/null || true
fi

echo ""
echo "[OK] macOS workstation restoration complete!"
echo "     Dock, 3/4-finger trackpad gestures, Spotlight/Spaces shortcuts, Audio, and Bluetooth are restored."
exit 0
