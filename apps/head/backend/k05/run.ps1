param([Parameter(Mandatory=$true)][string]$Game,[Parameter(Mandatory=$true)][string]$Trial)
$ErrorActionPreference='Stop'
function Get-PaletteHash([string]$Path) {
 $sha=[Security.Cryptography.SHA256]::Create()
 $stream=[IO.File]::OpenRead($Path)
 try {return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','')} finally {$stream.Dispose();$sha.Dispose()}
}
$gameRoot=(Resolve-Path -LiteralPath $Game).Path
$dir=(Resolve-Path $Trial).Path
$packages=foreach($role in (Get-Content "$dir/jobs.json" -Raw -Encoding UTF8|ConvertFrom-Json).PSObject.Properties.Name){
 if($role -cnotmatch '^[a-z0-9_]{1,32}$'){throw 'bad role'}
 $rep=Get-Content "$dir/report_$role.json" -Raw -Encoding UTF8|ConvertFrom-Json
 @{source="$dir/delivery/kf05_palette_$role.zipmod";path="mods/kf05_palette_$role.zipmod";hash=$rep.sha256}
}
if(Get-Process Koikatu,CharaStudio -ErrorAction SilentlyContinue){throw 'Game already open'}
$run=Join-Path $dir trial
if(!(Test-Path $run)){New-Item -ItemType Directory -Path $run | Out-Null}elseif((Test-Path "$run/status.txt") -or (Test-Path "$run/done0.txt")){throw "used trial"}
$logDir=Join-Path $env:TEMP ("kf05tone-"+[guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $logDir | Out-Null
if(Test-Path "$gameRoot/BepInEx/LogOutput.log"){Copy-Item -LiteralPath "$gameRoot/BepInEx/LogOutput.log" -Destination "$logDir/previous.log"}
$files=@{}
$proc=$null
try {
 foreach($item in (@($packages)+@(
  @{source="$dir/KF05_ToneTest.dll";path='BepInEx/plugins/KF05_ToneTest.dll';hash=''}
  ))){
  $full=Join-Path $gameRoot $item.path
  $h=(Get-PaletteHash $item.source)
  if($item.hash -and $h -ne $item.hash){throw 'file changed'}
  [System.IO.File]::Copy($item.source,$full,$false)
  $files[$full]=$h
 }
 Set-Content -LiteralPath "$run/request" -Value "One-time maker test"
 $env:KF05_TONE_TEST=$run
 $proc=Start-Process -FilePath "$gameRoot/Koikatu.exe" -WorkingDirectory $gameRoot -ArgumentList "-femalemaker -screen-fullscreen 0 -screen-width 1280 -screen-height 720 -logFile `"$logDir/unity.log`"" -WindowStyle Hidden -PassThru
 "PID $($proc.Id) log $logDir"
 while(!$proc.WaitForExit(2000)){
  if(((Test-Path "$run/status.txt") -and (Get-Content "$run/status.txt" -Tail 1 -ErrorAction SilentlyContinue) -match ' end$| timeout ') -or ((Get-Date)-$proc.StartTime).TotalSeconds -gt 1220){
   if(!$proc.WaitForExit(12000)){$proc.Kill();$proc.WaitForExit()}
  }
 }
 "exit $($proc.ExitCode)"
 if(Test-Path "$run/status.txt"){Get-Content "$run/status.txt" -Tail 4}
}finally{
 if(!$proc -or $proc.HasExited){
  foreach($path in $files.Keys){
   if((Test-Path -LiteralPath $path) -and (Get-PaletteHash $path) -eq $files[$path]){
    Remove-Item -LiteralPath $path
   }
  }
  'Temporary mod and probe cleanup complete'
 }
}
