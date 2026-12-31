# Offline launch tests: never install software or request elevation.
$ErrorActionPreference='Stop'
. "$PSScriptRoot\..\prepare_head.ps1"
function Expect-Stop($action,$pattern) {
    try { & $action } catch {
        if ($_.Exception.Message -match $pattern) {return}
        throw
    }
    throw "Expected failure $pattern"
}
Expect-Stop {Assert-MicrosoftInstaller "$env:SystemRoot\System32\cmd.exe"} 'VC\+\+'
$temp=Join-Path $env:TEMP ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $temp|Out-Null
try {
    function Receive-OfficialFile($url,$dest){Set-Content -LiteralPath $dest -Value 'invalid'}
    Expect-Stop {Install-HeadBlender $temp} 'SHA-256'
    function Assert-MicrosoftInstaller($file){}
    function Start-Process($FilePath,$ArgumentList,$Verb,[switch]$Wait,[switch]$PassThru){
        if ($Verb -ne 'RunAs' -or $ArgumentList -notcontains '/norestart'){throw 'arguments'}
        if ($code -eq -1){throw 'Cancelled'}
        return @{ExitCode=$code}
    }
    function Test-VCRuntime {return $ready}
    $code=3010
    Expect-Stop {Install-VCRuntime $temp} '重启'
    $code=-1
    Expect-Stop {Install-VCRuntime $temp} 'Cancelled'
    $code=0
    $ready=$false
    Expect-Stop {Install-VCRuntime $temp} '复检失败'
    $ready=$true
    Install-VCRuntime $temp
    Write-Host 'Prerequisite tests OK'
} finally {
    Remove-Item -LiteralPath "$temp\blender.zip","$temp\VC_redist.x64.exe" -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $temp
}
