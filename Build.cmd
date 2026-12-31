@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "KFH_OPTION="
if /i "%~1"=="--folder-only" set "KFH_OPTION=--folder-only"
if /i "%~1"=="--check" set "KFH_OPTION=--check"
echo KoiForge Head - preparing verified Python runtime
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command ^
  "$ErrorActionPreference='Stop'; function Get-KfhDigest($file){$s=[IO.File]::OpenRead($file); $a=[Security.Cryptography.SHA256]::Create(); try {return [BitConverter]::ToString($a.ComputeHash($s)).Replace('-','')} finally {$s.Dispose();$a.Dispose()}}; $hash='8649692de846c56a7189d6dae5c322ab20deb1b5908b6f39426b62a36f39415d';" ^
  "$cache=New-Item -ItemType Directory -Path '.head-cache' -Force; if ($cache.Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Cache link'}; $zip=Join-Path $cache.FullName $hash;" ^
  "if (!(Test-Path -LiteralPath $zip) -or (Get-KfhDigest $zip) -ne $hash){$partial=$zip+'.'+[guid]::NewGuid().ToString('N')+'.part'; & ($env:SystemRoot+'\System32\curl.exe') -q -fLsS --proto '=https' --proto-redir '=https' --connect-timeout 20 --retry 3 --retry-all-errors --speed-limit 100 --speed-time 45 --max-time 300 -o $partial 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.zip'; if ($LASTEXITCODE -or (Get-KfhDigest $partial) -ne $hash){throw 'Python download or checksum failed'}; Move-Item -LiteralPath $partial -Destination $zip -Force};" ^
  "$base=[IO.Path]::GetFullPath($env:TEMP).TrimEnd('\'); $leaf='kfh-'+[guid]::NewGuid().ToString('N'); $tmp=Join-Path $base $leaf; $dir=New-Item -ItemType Directory -Path $tmp;" ^
  "try {Add-Type -AssemblyName System.IO.Compression.FileSystem; [IO.Compression.ZipFile]::ExtractToDirectory($zip,$dir.FullName); $opt=@(); if ($env:KFH_OPTION){$opt+= $env:KFH_OPTION}; & ($dir.FullName+'\python.exe') -I -B -u -X utf8 checks/bootstrap.py @opt; if ($LASTEXITCODE){throw 'Build failed'}} finally {if (($dir.Parent.FullName -eq $base) -and ($dir.Name -eq $leaf) -and !($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)){Remove-Item -LiteralPath $dir.FullName -Recurse -Force}}"
if errorlevel 1 (
  echo Build failed. See the error above.
  if not defined HEAD_BUILD_NO_OPEN pause
  exit /b 1
)
if not defined HEAD_BUILD_NO_OPEN if /i not "%~1"=="--check" start "" explorer.exe "%CD%\dist"
