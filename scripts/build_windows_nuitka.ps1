<#
.SYNOPSIS
  Build native Windows ExamProctor.exe, ExamProctorService.exe, and ExamProctorFaculty.exe
  with Nuitka (--standalone --msvc=latest) and package Student & Faculty MSI + Burn Setup EXEs
  via WiX Toolset v5.

.EXAMPLE
  .\scripts\build_windows_nuitka.ps1 -Version "1.0.0" -DefaultServerUrl "http://localhost:8473"
#>
[CmdletBinding()]
param(
  [string]$VenvPath = ".venv_build",
  [string]$Version = "1.0.0",
  [string]$DefaultServerUrl = "http://10.0.11.154:8473",
  [string]$CertThumbprint = $env:CODESIGN_CERT_THUMBPRINT,
  [string]$CertPfxPath = $env:CODESIGN_PFX_PATH,
  [string]$CertPfxPassword = $env:CODESIGN_PFX_PASSWORD,
  [string]$TimestampUrl = "http://timestamp.digicert.com",
  [switch]$SkipWix
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot

function Resolve-SignTool {
  $cmd = Get-Command signtool -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  $sdkRoot = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
  if (Test-Path $sdkRoot) {
    $found = Get-ChildItem -Path $sdkRoot -Recurse -Filter "signtool.exe" -ErrorAction SilentlyContinue |
      Where-Object { $_.FullName -match '\\x64\\signtool\.exe$' } |
      Sort-Object FullName -Descending |
      Select-Object -First 1
    if ($found) { return $found.FullName }
  }
  throw "signtool.exe not found on PATH or under Windows Kits 10 SDK."
}

function Invoke-CodeSign {
  param(
    [Parameter(Mandatory = $true)][string[]]$Files
  )
  if (-not $CertThumbprint -and -not $CertPfxPath) { return }
  $SignTool = Resolve-SignTool
  foreach ($f in $Files) {
    if (-not (Test-Path $f)) { throw "Cannot sign missing artifact: $f" }
    $signArgs = @("sign")
    if ($CertPfxPath) {
      $signArgs += @("/f", $CertPfxPath)
      if ($CertPfxPassword) { $signArgs += @("/p", $CertPfxPassword) }
    } else {
      $signArgs += @("/sha1", $CertThumbprint)
    }
    $signArgs += @("/fd", "SHA256", "/tr", $TimestampUrl, "/td", "SHA256", $f)
    & $SignTool @signArgs
    if ($LASTEXITCODE -ne 0) { throw "signtool sign failed ($LASTEXITCODE) on $f" }
    & $SignTool verify /pa /all $f
    if ($LASTEXITCODE -ne 0) { throw "signtool verify failed ($LASTEXITCODE) on $f" }
  }
}

try {
  $PyExe = Join-Path $RepoRoot "$VenvPath\Scripts\python.exe"
  if (-not (Test-Path $PyExe)) {
    throw "Build virtualenv python not found at '$PyExe'. Create .venv_build first."
  }

  Write-Host "=== [1/7] Verifying .venv_build dependencies ===" -ForegroundColor Cyan
  & $PyExe -c "import PySide6.QtWebEngineWidgets, nuitka, win32api, psutil, certifi; print('BUILD DEPS OK')"
  if ($LASTEXITCODE -ne 0) { throw "Missing required Python packages in $VenvPath" }

  # Normalize semantic version to 4-part WiX compatible form
  $CleanVer = ($Version -replace '[^0-9\.]', '')
  if (-not $CleanVer) { $CleanVer = "1.0.0" }
  $MsiVer = if (($CleanVer.Split('.')).Count -ge 4) { $CleanVer } else { "$CleanVer.0" }

  $WorkDir = Join-Path $RepoRoot "build\windows"
  $NuitkaAppOut = Join-Path $WorkDir "nuitka_app"
  $NuitkaFacOut = Join-Path $WorkDir "nuitka_faculty"
  $NuitkaSvcOut = Join-Path $WorkDir "nuitka_svc"
  $StageDir = Join-Path $WorkDir "stage"
  $StageFacDir = Join-Path $WorkDir "stage_faculty"
  $OutDir = Join-Path $WorkDir "out"
  $IconDir = Join-Path $RepoRoot "installer\assets"
  $IconPath = Join-Path $IconDir "ExamProctor.ico"

  New-Item -ItemType Directory -Force -Path $WorkDir, $NuitkaAppOut, $NuitkaFacOut, $NuitkaSvcOut, $StageDir, $StageFacDir, $OutDir, $IconDir | Out-Null

  Write-Host "=== [2/7] Generating ExamProctor.ico & _build_config.py ===" -ForegroundColor Cyan
  & $PyExe (Join-Path $RepoRoot "installer\generate_icons.py") $IconDir
  if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

  $BuildConfigPath = Join-Path $RepoRoot "client_agent\_build_config.py"
  $AgentHashPy = @'
import hashlib, pathlib
root = pathlib.Path(r"__REPO_ROOT__") / "client_agent"
files = ("app_main.py","logging_setup.py","posix_daemon.py","proctor_agent.py","proctor_agent_posix.py","web_shell.py","windows_service.py")
h = hashlib.sha256()
h.update("__VER__".encode("utf-8"))
for fn in files:
    p = root / fn
    h.update(f"\n--{fn}--\n".encode("utf-8"))
    if p.is_file():
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
print(h.hexdigest()[:24])
'@.Replace("__REPO_ROOT__", $RepoRoot).Replace("__VER__", $CleanVer)
  $BundleHash = ($AgentHashPy | & $PyExe -).Trim()
  $BuildStamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddHHmmss")
  $EscapedUrl = $DefaultServerUrl.Replace('\', '\\').Replace('"', '\"')
  @"
# Auto-generated during native build; do not commit production URLs.
DEFAULT_SERVER_URL = "$EscapedUrl"
BUILD_VERSION = "$CleanVer"
BUILD_ID = "$BuildStamp"
AGENT_BUNDLE_HASH = "$BundleHash"
APP_ROLE = "student"
"@ | Set-Content -Path $BuildConfigPath -Encoding UTF8

  try {
    Write-Host "=== [3/7] Compiling ExamProctorService.exe with Nuitka (MSVC standalone) ===" -ForegroundColor Cyan
    $SvcArgs = @(
      "-m", "nuitka",
      "--standalone",
      "--msvc=latest",
      "--assume-yes-for-downloads",
      "--windows-console-mode=disable",
      "--include-windows-runtime-dlls=yes",
      "--windows-icon-from-ico=$IconPath",
      "--include-module=win32serviceutil",
      "--include-module=win32service",
      "--include-module=win32event",
      "--include-module=servicemanager",
      "--include-module=win32timezone",
      "--include-module=logging_setup",
      "--include-module=proctor_agent",
      "--include-module=certifi",
      "--include-package=psutil",
      "--nofollow-import-to=unittest",
      "--nofollow-import-to=pytest",
      "--nofollow-import-to=client_agent",
      "--output-dir=$NuitkaSvcOut",
      "--output-filename=ExamProctorService.exe",
      "--company-name=Universal Ai University",
      "--product-name=ExamProctor Service",
      "--file-version=$MsiVer",
      "--product-version=$MsiVer",
      (Join-Path $RepoRoot "client_agent\windows_service.py")
    )
    & $PyExe @SvcArgs
    if ($LASTEXITCODE -ne 0) { throw "Nuitka compilation of ExamProctorService.exe failed" }

    Write-Host "=== [4/7] Compiling ExamProctor.exe with Nuitka + PySide6 WebEngine ===" -ForegroundColor Cyan
    $AppArgs = @(
      "-m", "nuitka",
      "--standalone",
      "--msvc=latest",
      "--assume-yes-for-downloads",
      "--windows-console-mode=disable",
      "--include-windows-runtime-dlls=yes",
      "--enable-plugin=pyside6",
      "--include-qt-plugins=sensible",
      "--noinclude-data-files=*.debug.pak",
      "--noinclude-data-files=*.debug.bin",
      "--include-module=proctor_agent",
      "--include-module=web_shell",
      "--include-module=logging_setup",
      "--include-module=windows_service",
      "--include-module=_build_config",
      "--include-module=PySide6.QtWebChannel",
      "--include-module=PySide6.QtNetwork",
      "--include-module=certifi",
      "--include-package=psutil",
      "--nofollow-import-to=unittest",
      "--nofollow-import-to=pytest",
      "--nofollow-import-to=proctor_agent_posix",
      "--nofollow-import-to=posix_daemon",
      "--nofollow-import-to=client_agent",
      "--windows-icon-from-ico=$IconPath",
      "--output-dir=$NuitkaAppOut",
      "--output-filename=ExamProctor.exe",
      "--company-name=Universal Ai University",
      "--product-name=ExamProctor",
      "--file-version=$MsiVer",
      "--product-version=$MsiVer",
      (Join-Path $RepoRoot "client_agent\app_main.py")
    )
    & $PyExe @AppArgs
    if ($LASTEXITCODE -ne 0) { throw "Nuitka compilation of ExamProctor.exe failed" }

    Write-Host "=== [5/7] Compiling ExamProctorFaculty.exe with Nuitka + PySide6 WebEngine ===" -ForegroundColor Cyan
    @"
# Auto-generated during native build; do not commit production URLs.
DEFAULT_SERVER_URL = "$EscapedUrl"
BUILD_VERSION = "$CleanVer"
BUILD_ID = "$BuildStamp"
AGENT_BUNDLE_HASH = "$BundleHash"
APP_ROLE = "faculty"
"@ | Set-Content -Path $BuildConfigPath -Encoding UTF8

    $FacArgs = @(
      "-m", "nuitka",
      "--standalone",
      "--msvc=latest",
      "--assume-yes-for-downloads",
      "--windows-console-mode=disable",
      "--include-windows-runtime-dlls=yes",
      "--enable-plugin=pyside6",
      "--include-qt-plugins=sensible",
      "--noinclude-data-files=*.debug.pak",
      "--noinclude-data-files=*.debug.bin",
      "--include-module=web_shell",
      "--include-module=logging_setup",
      "--include-module=_build_config",
      "--include-module=PySide6.QtWebChannel",
      "--include-module=PySide6.QtNetwork",
      "--include-module=certifi",
      "--nofollow-import-to=unittest",
      "--nofollow-import-to=pytest",
      "--nofollow-import-to=proctor_agent",
      "--nofollow-import-to=proctor_agent_posix",
      "--nofollow-import-to=windows_service",
      "--nofollow-import-to=posix_daemon",
      "--nofollow-import-to=psutil",
      "--nofollow-import-to=client_agent",
      "--windows-icon-from-ico=$IconPath",
      "--output-dir=$NuitkaFacOut",
      "--output-filename=ExamProctorFaculty.exe",
      "--company-name=Universal Ai University",
      "--product-name=ExamProctor Faculty",
      "--file-version=$MsiVer",
      "--product-version=$MsiVer",
      (Join-Path $RepoRoot "client_agent\app_main.py")
    )
    & $PyExe @FacArgs
    if ($LASTEXITCODE -ne 0) { throw "Nuitka compilation of ExamProctorFaculty.exe failed" }
  } finally {
    if (Test-Path $BuildConfigPath) { Remove-Item -Force $BuildConfigPath -ErrorAction SilentlyContinue }
  }

  Write-Host "=== [6/7] Staging Student & Faculty runtimes, pruning debug/locale bloat & running --self-check ===" -ForegroundColor Cyan
  if (Test-Path $StageDir) { Remove-Item -Recurse -Force $StageDir }
  if (Test-Path $StageFacDir) { Remove-Item -Recurse -Force $StageFacDir }
  New-Item -ItemType Directory -Force -Path $StageDir, $StageFacDir | Out-Null

  $AppDist = Join-Path $NuitkaAppOut "app_main.dist"
  $FacDist = Join-Path $NuitkaFacOut "app_main.dist"
  $SvcDist = Join-Path $NuitkaSvcOut "windows_service.dist"
  if (-not (Test-Path $AppDist)) { throw "Missing Nuitka dist folder: $AppDist" }
  if (-not (Test-Path $FacDist)) { throw "Missing Nuitka dist folder: $FacDist" }
  if (-not (Test-Path $SvcDist)) { throw "Missing Nuitka dist folder: $SvcDist" }

  Copy-Item -Path (Join-Path $AppDist "*") -Destination $StageDir -Recurse -Force
  Copy-Item -Path (Join-Path $FacDist "*") -Destination $StageFacDir -Recurse -Force
  Copy-Item -Force "$IconPath" (Join-Path $StageDir "ExamProctor.ico")
  Copy-Item -Force "$IconPath" (Join-Path $StageFacDir "ExamProctor.ico")
  Copy-Item -Force (Join-Path $IconDir "ExamProctor.png") (Join-Path $StageDir "ExamProctor.png")
  Copy-Item -Force (Join-Path $IconDir "ExamProctor.png") (Join-Path $StageFacDir "ExamProctor.png")
  # Copy ExamProctorService.exe + any extra pywin32 DLLs not already in app dist without clobbering existing files
  Get-ChildItem -Path $SvcDist -Recurse -File | ForEach-Object {
    $Rel = $_.FullName.Substring($SvcDist.Length).TrimStart('\')
    $Dest = Join-Path $StageDir $Rel
    $DestParent = Split-Path -Parent $Dest
    if (-not (Test-Path $DestParent)) { New-Item -ItemType Directory -Force -Path $DestParent | Out-Null }
    if (-not (Test-Path $Dest) -or $_.Name -ieq "ExamProctorService.exe") {
      Copy-Item -Path $_.FullName -Destination $Dest -Force
    }
  }

  # Ensure opengl32sw.dll (Mesa software rasterizer for zero-GPU / basic display laptops) is staged if available
  $SwGlSrc = Join-Path $RepoRoot ".venv_build\Lib\site-packages\PySide6\opengl32sw.dll"
  if (Test-Path $SwGlSrc) {
    foreach ($CurStage in @($StageDir, $StageFacDir)) {
      $SwGlDstDir = Join-Path $CurStage "PySide6"
      if (Test-Path $SwGlDstDir) {
        Copy-Item -Path $SwGlSrc -Destination (Join-Path $SwGlDstDir "opengl32sw.dll") -Force
      }
    }
  }

  # Strip QtWebEngine debug resource packs and non-English translation/locale bloat before WiX harvests
  foreach ($CurStage in @($StageDir, $StageFacDir)) {
    Get-ChildItem -Path $CurStage -Recurse -File |
      Where-Object { $_.Name -like "*.debug.pak" -or $_.Name -like "*.debug.bin" } |
      Remove-Item -Force

    $TransDir = Join-Path $CurStage "PySide6\translations"
    if (Test-Path $TransDir) {
      Get-ChildItem -Path $TransDir -File -Filter "*.qm" |
        Where-Object { $_.Name -notmatch '^.*_en\.qm$' } |
        Remove-Item -Force
      $LocSub = Join-Path $TransDir "qtwebengine_locales"
      if (Test-Path $LocSub) {
        Get-ChildItem -Path $LocSub -File -Filter "*.pak" |
          Where-Object { $_.Name -ine "en-US.pak" } |
          Remove-Item -Force
      }
    }
  }

  # Verify required binaries, QtWebEngine files, certifi CA, and absence of debug packs
  foreach ($DirPair in @(@("Student", $StageDir), @("Faculty", $StageFacDir))) {
    $Label = $DirPair[0]
    $CurStage = $DirPair[1]
    foreach ($ReqFile in @(
      "QtWebEngineProcess.exe",
      "icudtl.dat",
      "v8_context_snapshot.bin",
      "qt6.conf",
      "qtwebengine_resources.pak",
      "qtwebengine_resources_100p.pak",
      "qtwebengine_resources_200p.pak",
      "qtwebengine_devtools_resources.pak",
      "en-US.pak",
      "cacert.pem"
    )) {
      $Found = Get-ChildItem -Path $CurStage -Recurse -Filter $ReqFile | Select-Object -First 1
      if (-not $Found -or $Found.Length -le 0) {
        throw "Mandatory runtime asset '$ReqFile' missing or empty in $Label stage ($CurStage)!"
      }
    }
    $DebugRemnants = Get-ChildItem -Path $CurStage -Recurse -File |
      Where-Object { $_.Name -like "*.debug.pak" -or $_.Name -like "*.debug.bin" }
    if ($DebugRemnants) {
      throw "Found unexpected debug resource file in $Label stage: $($DebugRemnants[0].FullName)"
    }
    $QtSubproc = Get-ChildItem -Path $CurStage -Recurse -Filter "QtWebEngineProcess.exe" | Select-Object -First 1
    Write-Host "Verified [$Label] runtime & QtWebEngineProcess: $($QtSubproc.FullName)" -ForegroundColor Green
  }

  # Execute non-destructive --self-check on all 3 compiled EXEs
  $SvcSelf = & (Join-Path $StageDir "ExamProctorService.exe") --self-check
  if ($LASTEXITCODE -ne 0) { throw "ExamProctorService.exe --self-check failed ($LASTEXITCODE)" }
  $StuSelf = & (Join-Path $StageDir "ExamProctor.exe") --self-check
  if ($LASTEXITCODE -ne 0) { throw "ExamProctor.exe --self-check failed ($LASTEXITCODE)" }
  $FacSelf = & (Join-Path $StageFacDir "ExamProctorFaculty.exe") --self-check
  if ($LASTEXITCODE -ne 0) { throw "ExamProctorFaculty.exe --self-check failed ($LASTEXITCODE)" }
  Write-Host "Self-check passed: Student + Faculty + Service EXEs verified" -ForegroundColor Green

  if ($CertThumbprint -or $CertPfxPath) {
    Write-Host "Signing staged executables..." -ForegroundColor Cyan
    Invoke-CodeSign -Files @(
      (Join-Path $StageDir "ExamProctor.exe"),
      (Join-Path $StageDir "ExamProctorService.exe"),
      (Join-Path $StageFacDir "ExamProctorFaculty.exe")
    )
  }

  if ($SkipWix) {
    Write-Host "SkipWix specified; build complete at $StageDir and $StageFacDir" -ForegroundColor Yellow
    return
  }

  Write-Host "=== [7/7] Packaging Student & Faculty MSI + Burn Setup.exe via WiX Toolset v5 ===" -ForegroundColor Cyan
  $WixExe = (Get-Command wix -ErrorAction SilentlyContinue).Source
  if (-not $WixExe) {
    $DotnetWix = Join-Path $env:USERPROFILE ".dotnet\tools\wix.exe"
    if (Test-Path $DotnetWix) { $WixExe = $DotnetWix }
  }
  if (-not $WixExe) { throw "wix CLI (WiX Toolset v5) not found on PATH or in $env:USERPROFILE\.dotnet\tools." }

  $ExtList = (& $WixExe extension list --global 2>&1) -join "`n"
  foreach ($ext in @("WixToolset.UI.wixext", "WixToolset.Util.wixext", "WixToolset.BootstrapperApplications.wixext")) {
    if ($ExtList -notmatch [regex]::Escape($ext)) {
      Write-Host "Installing WiX global extension $ext/5.0.2 ..." -ForegroundColor Yellow
      & $WixExe extension add -g "$ext/5.0.2"
    }
  }

  $MsiPath = Join-Path $OutDir "ExamProctor-x64.msi"
  $SetupPath = Join-Path $OutDir "ExamProctorSetup-x64.exe"
  $ProductWxs = Join-Path $RepoRoot "installer\windows\Product.wxs"
  $UiWxs = Join-Path $RepoRoot "installer\windows\ExamProctorUI.wxs"
  $BundleWxs = Join-Path $RepoRoot "installer\windows\Bundle.wxs"

  $FacMsiPath = Join-Path $OutDir "ExamProctorFaculty-x64.msi"
  $FacSetupPath = Join-Path $OutDir "ExamProctorFacultySetup-x64.exe"
  $FacProductWxs = Join-Path $RepoRoot "installer\windows\FacultyProduct.wxs"
  $FacBundleWxs = Join-Path $RepoRoot "installer\windows\FacultyBundle.wxs"

  $LicenseRtf = Join-Path $RepoRoot "installer\windows\License.rtf"
  $FacultyLicenseRtf = Join-Path $RepoRoot "installer\windows\FacultyLicense.rtf"
  $LogoPngPath = Join-Path $IconDir "ExamProctor_logo_64.png"
  $BannerBmpPath = Join-Path $IconDir "WixUIBanner.bmp"
  $DialogBmpPath = Join-Path $IconDir "WixUIDialog.bmp"

  & $WixExe build -arch x64 `
    -ext WixToolset.UI.wixext `
    -ext WixToolset.Util.wixext `
    -d "ProductVersion=$MsiVer" `
    -d "StageDir=$StageDir" `
    -d "IconPath=$IconPath" `
    -d "LicenseRtfPath=$LicenseRtf" `
    -d "BannerBmpPath=$BannerBmpPath" `
    -d "DialogBmpPath=$DialogBmpPath" `
    -d "DefaultServerUrl=$DefaultServerUrl" `
    "$ProductWxs" "$UiWxs" -o "$MsiPath"
  if ($LASTEXITCODE -ne 0) { throw "WiX Student MSI build failed" }

  & $WixExe build -arch x64 `
    -ext WixToolset.UI.wixext `
    -ext WixToolset.Util.wixext `
    -d "ProductVersion=$MsiVer" `
    -d "StageDir=$StageFacDir" `
    -d "IconPath=$IconPath" `
    -d "LicenseRtfPath=$FacultyLicenseRtf" `
    -d "BannerBmpPath=$BannerBmpPath" `
    -d "DialogBmpPath=$DialogBmpPath" `
    -d "DefaultServerUrl=$DefaultServerUrl" `
    "$FacProductWxs" "$UiWxs" -o "$FacMsiPath"
  if ($LASTEXITCODE -ne 0) { throw "WiX Faculty MSI build failed" }

  if ($CertThumbprint -or $CertPfxPath) {
    Write-Host "Signing MSI packages..." -ForegroundColor Cyan
    Invoke-CodeSign -Files @($MsiPath, $FacMsiPath)
  }

  & $WixExe build -arch x64 `
    -ext WixToolset.BootstrapperApplications.wixext `
    -d "ProductVersion=$MsiVer" `
    -d "MsiPath=$MsiPath" `
    -d "IconPath=$IconPath" `
    -d "LogoPngPath=$LogoPngPath" `
    -d "DefaultServerUrl=$DefaultServerUrl" `
    "$BundleWxs" -o "$SetupPath"
  if ($LASTEXITCODE -ne 0) { throw "WiX Student Burn Setup EXE build failed" }

  & $WixExe build -arch x64 `
    -ext WixToolset.BootstrapperApplications.wixext `
    -d "ProductVersion=$MsiVer" `
    -d "MsiPath=$FacMsiPath" `
    -d "IconPath=$IconPath" `
    -d "LogoPngPath=$LogoPngPath" `
    -d "DefaultServerUrl=$DefaultServerUrl" `
    "$FacBundleWxs" -o "$FacSetupPath"
  if ($LASTEXITCODE -ne 0) { throw "WiX Faculty Burn Setup EXE build failed" }

  if ($CertThumbprint -or $CertPfxPath) {
    Write-Host "Signing Burn Setup engines & bundles..." -ForegroundColor Cyan
    foreach ($bundleExe in @($SetupPath, $FacSetupPath)) {
      $engExe = "$bundleExe.engine.exe"
      & $WixExe burn detach "$bundleExe" -engine "$engExe"
      if ($LASTEXITCODE -ne 0) { throw "wix burn detach failed on $bundleExe" }
      Invoke-CodeSign -Files @($engExe)
      & $WixExe burn reattach "$bundleExe" -engine "$engExe" -o "$bundleExe"
      if ($LASTEXITCODE -ne 0) { throw "wix burn reattach failed on $bundleExe" }
      Remove-Item -Force $engExe -ErrorAction SilentlyContinue
      Invoke-CodeSign -Files @($bundleExe)
    }
  }

  # Validate MSI Property metadata via Python msilib
  $MsiValidatePy = @'
import msilib, sys
db = msilib.OpenDatabase(sys.argv[1], msilib.MSIDBOPEN_READONLY)
v = db.OpenView("SELECT Property, Value FROM Property")
v.Execute(None)
props = {}
while True:
    rec = v.Fetch()
    if rec is None:
        break
    props[rec.GetString(1)] = rec.GetString(2)
assert props.get("ProductName") == sys.argv[2], f"Unexpected ProductName: {props.get('ProductName')}"
assert props.get("UpgradeCode") == sys.argv[3], f"Unexpected UpgradeCode: {props.get('UpgradeCode')}"
assert props.get("ARPPRODUCTICON"), "Missing ARPPRODUCTICON"
print(f"{props['ProductName']} v{props.get('ProductVersion')} [{props['UpgradeCode']}]")
'@
  foreach ($MsiCheck in @(
    @{ Path = $MsiPath; Name = "ExamProctor"; UpgradeCode = "{B947E4D1-82C4-4C93-9B27-A14E209C5F12}" },
    @{ Path = $FacMsiPath; Name = "ExamProctor Faculty"; UpgradeCode = "{A73812F4-9C41-4807-B1D9-5B1A3309D641}" }
  )) {
    $MsiMeta = $MsiValidatePy | & $PyExe - "$($MsiCheck.Path)" "$($MsiCheck.Name)" "$($MsiCheck.UpgradeCode)"
    if ($LASTEXITCODE -ne 0) { throw "MSI metadata validation failed for $($MsiCheck.Path)" }
    Write-Host "Validated MSI metadata: $MsiMeta" -ForegroundColor Green
  }

  $RelAssets = Join-Path $RepoRoot "release-assets"
  New-Item -ItemType Directory -Force -Path $RelAssets | Out-Null
  Copy-Item -Force "$MsiPath", "$SetupPath", "$FacMsiPath", "$FacSetupPath" "$RelAssets\"
  Get-FileHash "$RelAssets\ExamProctor*" -Algorithm SHA256 | ForEach-Object {
    "$($_.Hash.ToLower())  $((Split-Path -Leaf $_.Path))"
  } | Set-Content -Encoding ASCII "$RelAssets\SHA256SUMS.txt"

  # Verify packaged output sizes (> 10 MB) and SHA256SUMS integrity
  foreach ($Artifact in @($MsiPath, $SetupPath, $FacMsiPath, $FacSetupPath)) {
    $fi = Get-Item $Artifact
    if ($fi.Length -lt 10MB) { throw "Packaged installer unexpectedly small ($($fi.Length) bytes): $Artifact" }
  }
  $ShaLines = Get-Content "$RelAssets\SHA256SUMS.txt"
  if ($ShaLines.Count -lt 4) { throw "SHA256SUMS.txt missing expected entries" }
  foreach ($line in $ShaLines) {
    $parts = $line -split '\s+', 2
    $actual = (Get-FileHash (Join-Path $RelAssets $parts[1]) -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $parts[0]) { throw "SHA256 mismatch for $($parts[1])" }
  }

  Write-Host "SUCCESS! Native Windows installers ready:" -ForegroundColor Green
  Write-Host "  Student MSI : $MsiPath" -ForegroundColor Green
  Write-Host "  Student EXE : $SetupPath" -ForegroundColor Green
  Write-Host "  Faculty MSI : $FacMsiPath" -ForegroundColor Green
  Write-Host "  Faculty EXE : $FacSetupPath" -ForegroundColor Green
  Write-Host "  Staged for Docker/Web at: $RelAssets" -ForegroundColor Green
}
finally {
  Pop-Location
}
