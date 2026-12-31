[CmdletBinding()]
param([switch]$Setup, [switch]$PrepareOnly)
$ErrorActionPreference='Stop'
$blenderHash='3849d17a682cba006075aaa3f3597ecb5c9c30ec31035b2e092c53e40679b535'
$blenderUrl='https://download.blender.org/release/Blender5.2/blender-5.2.2-windows-x64.zip'
$vcUrl='https://aka.ms/vc14/vc_redist.x64.exe'
$cache=Join-Path $env:LOCALAPPDATA 'KoiForgeHeadPortableResources\tools'
$folder=Join-Path $cache 'blender-5.2.2-windows-x64'
function Receive-OfficialFile($url,$dest) {
    Write-Host "正在下载 $url"
    & "$env:SystemRoot\System32\curl.exe" -q --proto '=https' --proto-redir '=https' --fail --location --progress-bar --retry 3 --retry-all-errors --connect-timeout 25 --max-time 1800 --output $dest $url
    if ($LASTEXITCODE) {throw '下载失败。请检查网络后重新启动，或按 README 手动安装。'}
}
function Test-VCRuntime {
    $info=Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    if ($info.Installed -ne 1) {return $false}
    foreach($dll in 'msvcp140.dll','vcruntime140.dll','vcruntime140_1.dll'){
        $file=Get-Item -LiteralPath "$env:SystemRoot\System32\$dll" -ErrorAction SilentlyContinue
        if (!$file -or $file.VersionInfo.FileMajorPart -ne 14 -or $file.VersionInfo.FileMinorPart -lt 44){return $false}
    }
    return $true
}
function Assert-MicrosoftInstaller($file) {
    $sig=Get-AuthenticodeSignature -LiteralPath $file
    $meta=(Get-Item -LiteralPath $file).VersionInfo
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,' -or $meta.OriginalFilename -ne 'VC_redist.x64.exe' -or $meta.ProductName -notmatch 'Microsoft Visual C\+\+.*Redistributable.*x64'){
        throw 'VC++ 安装程序未通过微软签名或产品校验，已停止。'
    }
}
function Install-VCRuntime($temp) {
    $file=Join-Path $temp 'VC_redist.x64.exe'
    Receive-OfficialFile $vcUrl $file
    Assert-MicrosoftInstaller $file
    Write-Host '准备安装微软 VC++ x64 运行库，请在 Windows 提示时确认。工作台不会自动重启电脑。'
    $proc=Start-Process -FilePath $file -ArgumentList '/install','/passive','/norestart' -Verb RunAs -Wait -PassThru
    if ($proc.ExitCode -eq 3010){throw 'VC++ 已安装。请重启电脑后再打开工作台。'}
    if ($proc.ExitCode -notin 0,1638 -or !(Test-VCRuntime)){throw "VC++ 安装或复检失败 ($($proc.ExitCode))。请手动安装或修复微软 VC++ v14 x64 运行库。"}
}
function Test-HeadBlender($exe) {
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)){return $false}
    try {
        $version=& $exe --version
        return ($LASTEXITCODE -eq 0 -and ($version -join '\n') -match '^Blender 5\.2\.')
    } catch {return $false}
}
function Install-HeadBlender($temp) {
    $zip=Join-Path $temp 'blender.zip'
    Receive-OfficialFile $blenderUrl $zip
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $blenderHash){throw 'Blender 下载文件 SHA-256 校验失败。请重新启动以重试。'}
    Write-Host '校验通过，正在解压 Blender 5.2.2 …'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($zip,(Join-Path $temp 'unpack'))
    $src=Join-Path $temp 'unpack\blender-5.2.2-windows-x64'
    if (!(Test-HeadBlender "$src\blender.exe")){throw '已下载的 Blender 无法启动，请检查系统兼容性。'}
    [IO.Directory]::Move($src,$folder)
}
function Initialize-HeadTools {
    if (![Environment]::Is64BitProcess -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64'){throw '需要 Windows x64 和 64 位 PowerShell。'}
    Write-Host '正在检查 VC++ 与 Blender 5.2 …'
    $temp=Join-Path $cache ([guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temp -Force | Out-Null
    try {
        if (!(Test-VCRuntime)){Install-VCRuntime $temp}
        if ($env:KOI_HEAD_BLENDER){
            $exe=$env:KOI_HEAD_BLENDER.Trim('"')
            if ($exe -notmatch '^[A-Za-z]:[\\/].*[\\/]blender\.exe$' -or !(Test-HeadBlender $exe)){throw 'KOI_HEAD_BLENDER 无效，请指向可运行的 Blender 5.2，或清除此变量后重试。'}
            return
        }
        foreach ($exe in "$PSScriptRoot\blender\blender.exe","$env:ProgramFiles\Blender Foundation\Blender 5.2\blender.exe","$folder\blender.exe"){
            if (Test-HeadBlender $exe){$env:KOI_HEAD_BLENDER=$exe;return}
        }
        if (Test-Path -LiteralPath $folder){throw "Blender 缓存异常，请备份并移走 $folder 后重试。"}
        Install-HeadBlender $temp
        $env:KOI_HEAD_BLENDER="$folder\blender.exe"
    } finally {
        if (([IO.Path]::GetDirectoryName($temp) -eq $cache) -and ((Split-Path $temp -Leaf) -match '^[0-9a-f]{32}$') -and (Test-Path -LiteralPath $temp)){
            Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
if ($MyInvocation.InvocationName -ne '.') {
    try {
        Initialize-HeadTools
        Write-Host "运行环境就绪：$env:KOI_HEAD_BLENDER"
        if ($PrepareOnly){exit 0}
        $options=@()
        if ($Setup){$options+='--setup'}
        & "$PSScriptRoot\python\python.exe" -I -B -X utf8 "$PSScriptRoot\launch_portable.py" @options
        exit $LASTEXITCODE
    } catch {Write-Host $_.Exception.Message -ForegroundColor Red;exit 1}
}
