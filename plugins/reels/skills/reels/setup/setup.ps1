# Reels setup, step one (Windows). Same job as setup.sh on a Mac.
# Fetches uv (a small Python manager) into the Reels folder, uses it to fetch Python 3.12,
# then hands over to setup.py. No admin password, nothing installed system-wide.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File setup\setup.ps1 [--check]
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with the progress bar on
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$SkillDir = Split-Path -Parent $PSScriptRoot
$RH = if ($env:REELS_HOME) { $env:REELS_HOME } else { Join-Path $HOME 'Reels' }
$Tools = Join-Path $RH '.tools'
$UvDir = Join-Path $Tools 'uv'
$Uv = Join-Path $UvDir 'uv.exe'
$UvVersion = '0.12.8'

if (-not (Test-Path $Uv)) {
  # Always the x86_64 build: on Windows ARM laptops it runs under emulation, and every package
  # the editor needs (MediaPipe included) has an x86_64 Windows build, but not all have an ARM one.
  $Name = 'uv-x86_64-pc-windows-msvc.zip'
  $Sum = 'e07acf3f8a29fe41f9e04b799c3325cb0e0893836bb222bf102829b45c679ad6'
  Write-Host "Fetching uv $UvVersion (the Python installer, about 20 MB, once) ..."
  New-Item -ItemType Directory -Force -Path $UvDir | Out-Null
  $Zip = Join-Path ([IO.Path]::GetTempPath()) $Name
  Invoke-WebRequest -UseBasicParsing "https://github.com/astral-sh/uv/releases/download/$UvVersion/$Name" -OutFile $Zip
  $Got = (Get-FileHash $Zip -Algorithm SHA256).Hash.ToLower()
  if ($Got -ne $Sum) {
    Remove-Item $Zip -Force
    Write-Host 'FAIL  The uv download did not match its checksum. Check the internet connection and run setup again.'
    exit 1
  }
  Expand-Archive -Path $Zip -DestinationPath $UvDir -Force
  Remove-Item $Zip -Force
}

$env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools 'python'
$env:UV_PYTHON_PREFERENCE = 'only-managed'
# x86_64 Python on every Windows machine, for the same reason as above
$PyRequest = 'cpython-3.12-windows-x86_64-none'
& $Uv python install $PyRequest --quiet
if ($LASTEXITCODE -ne 0) { Write-Host 'FAIL  Could not install Python 3.12. Run setup again; if it fails twice, send the error to Claude.'; exit 1 }
$Py = (& $Uv python find $PyRequest).Trim()
& $Py (Join-Path $SkillDir 'setup\setup.py') @args
exit $LASTEXITCODE
