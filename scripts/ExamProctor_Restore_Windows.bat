@echo off
setlocal EnableExtensions EnableDelayedExpansion
title ExamProctor — Emergency Workstation Restore (Windows)
echo ============================================================================
echo   ExamProctor Emergency Workstation Restore (Windows)
echo   Restores Task Manager, Explorer/Taskbar, Shortcuts, Touchpad, Audio, BT
echo ============================================================================
echo.

:: Request Administrator privileges once unless already elevated or running non-interactively
if /i not "%~1"=="--no-elevate" if /i not "%~1"=="--elevated" (
    net session >nul 2>&1
    if errorlevel 1 (
        echo Requesting Administrator permissions for system-wide policy recovery...
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '--elevated' -Verb RunAs" >nul 2>&1
        if not errorlevel 1 exit /b 0
        echo [WARN] Continuing with current-user recovery only - UAC declined/unavailable.
    )
)

:: 1. Run native installed ExamProctor --restore first if available
set "EP_EXE=%ProgramFiles%\ExamProctor\ExamProctor.exe"
if exist "%EP_EXE%" (
    echo [1/7] Running installed ExamProctor --restore ...
    start "" /wait "%EP_EXE%" --restore >nul 2>&1
) else (
    echo [1/7] Native ExamProctor.exe not found; running standalone OS restore...
)

:: 2. Clear system, explorer, hotkey, clipboard & EdgeUI lock policies across HKCU and HKLM
echo [2/7] Restoring Windows policies, Task Manager, Clipboard, Winlogon ^& Shortcuts...
for %%H in (HKCU HKLM) do (
    for %%K in (DisableTaskMgr DisableLockWorkstation DisableChangePassword DisableRegistryTools HideFastUserSwitching NoLogoff) do (
        reg delete "%%H\Software\Microsoft\Windows\CurrentVersion\Policies\System" /v "%%K" /f >nul 2>&1
    )
    for %%P in (
        "%%H\Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
        "%%H\SOFTWARE\Policies\Microsoft\Windows\Explorer"
        "%%H\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Policies\Explorer"
        "%%H\SOFTWARE\WOW6432Node\Policies\Microsoft\Windows\Explorer"
    ) do (
        for %%K in (NoWinKeys NoDesktop NoTrayContextMenu NoViewContextMenu DisabledHotkeys DisableVirtualDesktopManager NoWindowsHotKey ClassicShell NoLogoff NoClose) do (
            reg delete %%P /v "%%K" /f >nul 2>&1
        )
    )
    reg delete "%%H\SOFTWARE\Policies\Microsoft\Windows\System" /v "AllowClipboardHistory" /f >nul 2>&1
    reg delete "%%H\SOFTWARE\Policies\Microsoft\Windows\EdgeUI" /v "AllowEdgeSwipe" /f >nul 2>&1
    reg delete "%%H\SOFTWARE\Policies\Microsoft\Windows\EdgeUI" /v "TurnOffMultitaskingGestures" /f >nul 2>&1
    reg delete "%%H\SOFTWARE\Policies\Microsoft\Windows\EdgeUI" /f >nul 2>&1
)

reg add "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System" /v "shutdownwithoutlogon" /t REG_DWORD /d 1 /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced" /v "DisabledHotkeys" /f >nul 2>&1
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced" /v "TaskbarSd" /t REG_DWORD /d 1 /f >nul 2>&1
reg add "HKCU\Software\Microsoft\Clipboard" /v "EnableClipboardHistory" /t REG_DWORD /d 1 /f >nul 2>&1
reg add "HKCU\Software\Microsoft\Clipboard" /v "ClipboardHistoryCloudEnabled" /t REG_DWORD /d 1 /f >nul 2>&1

reg add "HKCU\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v "AutoRestartShell" /t REG_DWORD /d 1 /f >nul 2>&1
reg delete "HKCU\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v "Shell" /f >nul 2>&1
reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v "AutoRestartShell" /t REG_DWORD /d 1 /f >nul 2>&1
reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v "Shell" /t REG_SZ /d "explorer.exe" /f >nul 2>&1
reg delete "HKLM\SYSTEM\CurrentControlSet\Control\Keyboard Layout" /v "Scancode Map" /f >nul 2>&1
reg add "HKCU\Control Panel\Desktop" /v "ScreenSaveActive" /t REG_SZ /d "1" /f >nul 2>&1
reg add "HKCU\Control Panel\Desktop" /v "ForegroundLockTimeout" /t REG_DWORD /d 0 /f >nul 2>&1
reg add "HKCU\Control Panel\Desktop" /v "TouchGestureSetting" /t REG_DWORD /d 1 /f >nul 2>&1

:: Also clear policies in any loaded HKU user SID hives (local S-1-5-21-* and Entra ID S-1-12-1-*)
for /f "tokens=*" %%S in ('reg query HKU 2^>nul ^| findstr /R /I "^HKEY_USERS\\S-1-5-21- ^HKEY_USERS\\S-1-12-1-" ^| findstr /V /I "_Classes"') do (
    for %%K in (DisableTaskMgr DisableLockWorkstation DisableChangePassword DisableRegistryTools HideFastUserSwitching NoLogoff) do (
        reg delete "%%S\Software\Microsoft\Windows\CurrentVersion\Policies\System" /v "%%K" /f >nul 2>&1
    )
    for %%K in (NoWinKeys NoDesktop NoTrayContextMenu NoViewContextMenu DisabledHotkeys DisableVirtualDesktopManager NoWindowsHotKey ClassicShell NoLogoff NoClose DisableNotificationCenter) do (
        reg delete "%%S\Software\Microsoft\Windows\CurrentVersion\Policies\Explorer" /v "%%K" /f >nul 2>&1
        reg delete "%%S\SOFTWARE\Policies\Microsoft\Windows\Explorer" /v "%%K" /f >nul 2>&1
    )
    reg add "%%S\Software\Microsoft\Windows\CurrentVersion\PushNotifications" /v "ToastEnabled" /t REG_DWORD /d 1 /f >nul 2>&1
    reg add "%%S\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_TOASTS_ENABLED" /t REG_DWORD /d 1 /f >nul 2>&1
    reg add "%%S\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_ALLOW_NOTIFICATION_SOUND" /t REG_DWORD /d 1 /f >nul 2>&1
    reg delete "%%S\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_ALLOW_CRITICAL_TOASTS_ABOVE_LOCK" /f >nul 2>&1
    reg delete "%%S\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_ALLOW_TOASTS_ABOVE_LOCK" /f >nul 2>&1
    reg add "%%S\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced" /v "EnableBalloonTips" /t REG_DWORD /d 1 /f >nul 2>&1
    reg delete "%%S\Software\Microsoft\Windows\CurrentVersion\GameDVR" /v "AppCaptureEnabled" /f >nul 2>&1
    reg delete "%%S\System\GameConfigStore" /v "GameDVR_Enabled" /f >nul 2>&1
    reg add "%%S\Control Panel\Desktop" /v "ForegroundLockTimeout" /t REG_DWORD /d 0 /f >nul 2>&1
    reg delete "%%S\SOFTWARE\Policies\Microsoft\Windows\System" /v "AllowClipboardHistory" /f >nul 2>&1
    reg delete "%%S\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced" /v "DisabledHotkeys" /f >nul 2>&1
    reg add "%%S\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced" /v "TaskbarSd" /t REG_DWORD /d 1 /f >nul 2>&1
    reg add "%%S\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v "AutoRestartShell" /t REG_DWORD /d 1 /f >nul 2>&1
    reg delete "%%S\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v "Shell" /f >nul 2>&1
    reg add "%%S\Control Panel\Desktop" /v "TouchGestureSetting" /t REG_DWORD /d 1 /f >nul 2>&1
    reg delete "%%S\SOFTWARE\Policies\Microsoft\Windows\EdgeUI" /v "AllowEdgeSwipe" /f >nul 2>&1
    reg delete "%%S\SOFTWARE\Policies\Microsoft\Windows\EdgeUI" /v "TurnOffMultitaskingGestures" /f >nul 2>&1
    reg delete "%%S\SOFTWARE\Policies\Microsoft\Windows\EdgeUI" /f >nul 2>&1
)

:: 3. Restore Accessibility keys (FilterKeys / StickyKeys / ToggleKeys)
echo [3/7] Restoring Accessibility (FilterKeys, StickyKeys, ToggleKeys)...
if exist "%ProgramData%\ExamProctor\state\orig_accessibility.reg" (
    reg import "%ProgramData%\ExamProctor\state\orig_accessibility.reg" >nul 2>&1
)
reg add "HKCU\Control Panel\Accessibility\StickyKeys" /v "Flags" /t REG_SZ /d "506" /f >nul 2>&1
reg add "HKCU\Control Panel\Accessibility\Keyboard Response" /v "Flags" /t REG_SZ /d "122" /f >nul 2>&1
reg add "HKCU\Control Panel\Accessibility\Keyboard Response" /v "DelayBeforeAcceptance" /t REG_SZ /d "0" /f >nul 2>&1
reg add "HKCU\Control Panel\Accessibility\Keyboard Response" /v "AutoRepeatDelay" /t REG_SZ /d "0" /f >nul 2>&1
reg add "HKCU\Control Panel\Accessibility\Keyboard Response" /v "AutoRepeatRate" /t REG_SZ /d "0" /f >nul 2>&1
reg add "HKCU\Control Panel\Accessibility\Keyboard Response" /v "BounceTime" /t REG_SZ /d "0" /f >nul 2>&1
reg add "HKCU\Control Panel\Accessibility\ToggleKeys" /v "Flags" /t REG_SZ /d "58" /f >nul 2>&1

:: 4. Restore 3-finger / 4-finger Precision Touchpad & vendor gestures
echo [4/7] Restoring Precision Touchpad 3-finger ^& 4-finger gestures...
if exist "%ProgramData%\ExamProctor\state\orig_touchpad.reg" (
    reg import "%ProgramData%\ExamProctor\state\orig_touchpad.reg" >nul 2>&1
)
if exist "%ProgramData%\ExamProctor\state\touchpad_lock_backup.json" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "try { $tp = Get-Content -Raw '%ProgramData%\ExamProctor\state\touchpad_lock_backup.json' | ConvertFrom-Json; " ^
        "foreach ($prop in $tp.PSObject.Properties) { " ^
        "$parts = $prop.Name -split '\|'; $tag = $parts[0]; " ^
        "$hive = if ($tag -eq 'HKLM') { 'HKLM:' } elseif ($tag -match '^S-1-') { 'Registry::HKEY_USERS\' + $tag } else { continue }; " ^
        "$val = [int]$prop.Value.v; " ^
        "if ($parts.Length -eq 2 -and $parts[1] -eq 'TouchGestureSetting') { Set-ItemProperty -Path ($hive + '\Control Panel\Desktop') -Name 'TouchGestureSetting' -Value $val -ErrorAction SilentlyContinue } " ^
        "elseif ($parts.Length -eq 3 -and $parts[1] -eq 'PTP') { Set-ItemProperty -Path ($hive + '\Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad') -Name $parts[2] -Value $val -ErrorAction SilentlyContinue } " ^
        "elseif ($parts.Length -eq 3 -and $parts[1] -eq 'EDGEUI') { $ep = $hive + '\SOFTWARE\Policies\Microsoft\Windows\EdgeUI'; if (Test-Path $ep) { Set-ItemProperty -Path $ep -Name $parts[2] -Value $val -ErrorAction SilentlyContinue } } " ^
        "} } catch {}" >nul 2>&1
)
for %%H in (HKCU HKLM) do (
    for %%T in (
        ThreeFingerSlideEnabled FourFingerSlideEnabled ThreeFingerTapEnabled FourFingerTapEnabled
        ThreeFingerSwipeEnabled FourFingerSwipeEnabled ThreeFingerSlideHorzAction ThreeFingerSlideVertAction
        FourFingerSlideHorzAction FourFingerSlideVertAction ThreeFingerTapAction FourFingerTapAction
        ThreeFingerHorzAction ThreeFingerUpAction ThreeFingerDownAction
        FourFingerHorzAction FourFingerUpAction FourFingerDownAction EnableEdgy AllowEdgeSwipe
    ) do (
        reg query "%%H\Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad" /v "%%T" >nul 2>&1 && (
            reg add "%%H\Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad" /v "%%T" /t REG_DWORD /d 1 /f >nul 2>&1
        )
    )
    for %%T in (ThreeFingerSlideEnabled FourFingerSlideEnabled ThreeFingerTapEnabled FourFingerTapEnabled ThreeFingerSwipeEnabled FourFingerSwipeEnabled EnableEdgy AllowEdgeSwipe) do (
        reg add "%%H\Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad" /v "%%T" /t REG_DWORD /d 1 /f >nul 2>&1
    )
    for %%P in (
        "%%H\Software\Elantech\SmartPad"
        "%%H\Software\Elantech\Gesture"
    ) do (
        for %%K in (ThreeFinger_Swipe_Enable ThreeFinger_Tap_Enable FourFinger_Swipe_Enable FourFinger_Tap_Enable Edge_Swipe_Enable 3FingerSlideEnabled 4FingerSlideEnabled SwitchWindow_Enable ShowDesktop_Enable) do (
            reg query %%P /v "%%K" >nul 2>&1 && reg add %%P /v "%%K" /t REG_DWORD /d 1 /f >nul 2>&1
        )
    )
    for %%P in (
        "%%H\Software\Synaptics\SynTP\Defaults"
        "%%H\Software\Synaptics\SynTPEnh"
    ) do (
        for %%K in (3FingerGestures 4FingerGestures 3FingerSwipe 4FingerSwipe MultiFingerGestures) do (
            reg query %%P /v "%%K" >nul 2>&1 && reg add %%P /v "%%K" /t REG_DWORD /d 1 /f >nul 2>&1
        )
    )
    for %%P in (
        "%%H\Software\Alps\Apoint\Gesture"
        "%%H\Software\Alps\Apoint"
    ) do (
        for %%K in (ThreeFingerGesture FourFingerGesture ThreeFingerSwipe FourFingerSwipe MultiFingerEnable) do (
            reg query %%P /v "%%K" >nul 2>&1 && reg add %%P /v "%%K" /t REG_DWORD /d 1 /f >nul 2>&1
        )
    )
    reg query "%%H\Software\ASUS\ASUS Smart Gesture" /v "ThreeFingerSwipe" >nul 2>&1 && (
        for %%K in (ThreeFingerSwipe FourFingerSwipe ThreeFingerTap FourFingerTap) do (
            reg add "%%H\Software\ASUS\ASUS Smart Gesture" /v "%%K" /t REG_DWORD /d 1 /f >nul 2>&1
        )
    )
)

:: 5. Remove ExamProctor student lockdown firewall rules (preserving server host rules if present)
echo [5/7] Removing ExamProctor firewall restrictions...
for %%R in (
    "ExamProctor - HTTP (Port 8080)" "ExamProctor - HTTP (Port 8000)" "ExamProctor - HTTP (Port 80)"
    "ExamProctor - HTTP (Custom)" "ExamProctor - HTTP Outbound" "ExamProctor - HTTPS Outbound"
    "ExamProctor - HTTPS Redirect" "ExamProctor - Dev Port Outbound" "ExamProctor - Dev Port"
    "ExamProctor - WebSocket"
    "UAI Exam - HTTP (Port 8080)" "UAI Exam - HTTP (Port 8000)" "UAI Exam - HTTP (Port 80)"
    "UAI Exam - HTTP (Custom)" "UAI Exam - HTTP Outbound" "UAI Exam - HTTPS Outbound"
    "UAI Exam - HTTPS Redirect" "UAI Exam - Dev Port Outbound" "UAI Exam - Dev Port" "UAI Exam - WebSocket"
) do (
    netsh advfirewall firewall delete rule name=%%R >nul 2>&1
)
netsh advfirewall set allprofiles firewallpolicy blockinbound,allowoutbound >nul 2>&1

:: 6. Re-enable Clipboard, Bluetooth & Audio services, remote-support manual start, radios, and PnP devices
echo [6/7] Re-enabling Clipboard, Bluetooth Radio, Audio services ^& Win32 SPI state...
for %%S in (cbdhsvc bthserv Audiosrv) do (
    sc config %%S start= auto >nul 2>&1
    net start %%S >nul 2>&1
)
for %%R in (chromoting "Chrome Remote Desktop Service" TeamViewer AnyDesk rustdesk) do (
    sc query %%R >nul 2>&1 && sc config %%R start= demand >nul 2>&1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "try { Get-NetFirewallRule -DisplayName 'ExamProctor - Lock*','ExamProctor - Server (Port *','ExamProctor - HTTP*','ExamProctor - HTTPS*','ExamProctor - Dev Port*','ExamProctor - WebSocket','UAI Exam - *','*sandbox*block*' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue } catch {}; " ^
    "try { Get-PnpDevice -Class Bluetooth,AudioEndpoint,Mouse,HIDClass -ErrorAction SilentlyContinue | Where-Object { $_.Status -ne 'OK' -or $_.ConfigManagerErrorCode -eq 22 } | Enable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue } catch {}; " ^
    "try { Add-Type -AssemblyName System.Runtime.WindowsRuntime; $null = [Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType=WindowsRuntime]; " ^
    "$op = [Windows.Devices.Radios.Radio]::GetRadiosAsync(); " ^
    "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod })[0]; " ^
    "$radios = $asTask.MakeGenericMethod([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]).Invoke($null, @($op)).GetAwaiter().GetResult(); " ^
    "foreach ($r in $radios) { if ($r.Kind -eq 'Bluetooth' -and $r.State -ne 'On') { $null = $r.SetStateAsync('On') } } } catch {}; " ^
    "try { $sig = '[DllImport(\"user32.dll\")] public static extern bool SystemParametersInfoW(uint a,uint b,IntPtr c,uint d); [DllImport(\"user32.dll\")] public static extern bool LockSetForegroundWindow(uint f); [DllImport(\"user32.dll\",CharSet=CharSet.Unicode)] public static extern IntPtr FindWindowW(string c,string w); [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr h,int s); [DllImport(\"user32.dll\")] public static extern bool EnableWindow(IntPtr h,bool e); [DllImport(\"user32.dll\",CharSet=CharSet.Unicode)] public static extern bool SendNotifyMessageW(IntPtr h,uint m,IntPtr w,string l);'; " ^
    "$u = Add-Type -MemberDefinition $sig -Name 'UaiWinRestore' -Namespace 'ExamProctor' -PassThru; " ^
    "$gv = [System.Runtime.InteropServices.Marshal]::AllocHGlobal(4); [System.Runtime.InteropServices.Marshal]::WriteInt32($gv, 0x1F); " ^
    "$null = $u::SystemParametersInfoW(0x201B, 0, $gv, 1); [System.Runtime.InteropServices.Marshal]::FreeHGlobal($gv); " ^
    "$null = $u::SystemParametersInfoW(0x2001, 0, [IntPtr]::Zero, 3); $null = $u::LockSetForegroundWindow(2); " ^
    "foreach ($cls in @('Shell_TrayWnd','Shell_SecondaryTrayWnd')) { $h = $u::FindWindowW($cls, $null); if ($h -ne [IntPtr]::Zero) { $null = $u::ShowWindow($h, 5); $null = $u::EnableWindow($h, $true) } }; " ^
    "foreach ($p in @('Policy','PrecisionTouchPad','TouchGestureSetting')) { $null = $u::SendNotifyMessageW([IntPtr](-1), 0x001A, [IntPtr]::Zero, $p) } } catch {}" >nul 2>&1

:: 7. Ensure Windows Explorer / Taskbar shell is running and clean stale crash checkpoint / backup files if no exam is running
echo [7/7] Verifying Windows Explorer (Taskbar ^& Desktop)...
tasklist /FI "IMAGENAME eq explorer.exe" 2>nul | find /I "explorer.exe" >nul
if errorlevel 1 (
    start "" "%SystemRoot%\explorer.exe"
)
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\PushNotifications" /v "ToastEnabled" /t REG_DWORD /d 1 /f >nul 2>&1
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_TOASTS_ENABLED" /t REG_DWORD /d 1 /f >nul 2>&1
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_ALLOW_NOTIFICATION_SOUND" /t REG_DWORD /d 1 /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_ALLOW_CRITICAL_TOASTS_ABOVE_LOCK" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings" /v "NOC_GLOBAL_SETTING_ALLOW_TOASTS_ABOVE_LOCK" /f >nul 2>&1
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced" /v "EnableBalloonTips" /t REG_DWORD /d 1 /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\GameDVR" /v "AppCaptureEnabled" /f >nul 2>&1
reg delete "HKCU\System\GameConfigStore" /v "GameDVR_Enabled" /f >nul 2>&1
for %%H in (HKCU HKLM) do (
    reg delete "%%H\Software\Policies\Microsoft\Windows\Explorer" /v "DisableNotificationCenter" /f >nul 2>&1
)
tasklist /FI "IMAGENAME eq ExamProctor.exe" 2>nul | find /I "ExamProctor.exe" >nul
if errorlevel 1 (
    for %%F in (recovery_checkpoint.json touchpad_lock_backup.json orig_bt_radio.json notification_state.json) do (
        if exist "%ProgramData%\ExamProctor\state\%%F" del /F /Q "%ProgramData%\ExamProctor\state\%%F" >nul 2>&1
        if exist "%ProgramData%\ExamProctor\%%F" del /F /Q "%ProgramData%\ExamProctor\%%F" >nul 2>&1
    )
)

echo.
echo [OK] Workstation restoration complete. Task Manager, Explorer, Touchpad, Audio, and Bluetooth have been restored.
echo      If any setting requires a UI refresh, sign out and back in or press Ctrl+Shift+Esc once.
echo.
if /i not "%~1"=="--nopause" if /i not "%~2"=="--nopause" pause
exit /b 0
