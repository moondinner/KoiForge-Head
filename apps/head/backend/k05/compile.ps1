param([Parameter(Mandatory=$true)][string]$Game,[string]$OutDir)
$ErrorActionPreference='Stop'
$m=Join-Path $Game 'Koikatu_Data/Managed'
$core=Join-Path $Game 'BepInEx/core'
$ref=@('mscorlib','System','System.Core','UnityEngine','UnityEngine.UI','Assembly-CSharp','Assembly-CSharp-firstpass') | ForEach-Object {"/reference:$m\$_.dll"}
& "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe" /nologo /target:library /noconfig /nostdlib+ "/out:$OutDir\KF05_ToneTest.dll" @ref "/reference:$core\BepInEx.dll" "/reference:$Game\BepInEx\plugins\KKAPI.dll" "$PSScriptRoot\SkinCheck.cs"
if($LASTEXITCODE -ne 0){throw "compile failure"}
