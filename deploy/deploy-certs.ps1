param(
    [string]$FrontendHost = "root@106.14.143.151",
    [string]$CertZip = "assistance.mianba.vip_nginx.zip"
)

$ErrorActionPreference = "Stop"

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $utf8NoBom
[Console]::OutputEncoding = $utf8NoBom
$OutputEncoding = $utf8NoBom

if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
    $env:PATH = "C:\Windows\Sysnative\OpenSSH;C:\Windows\Sysnative;" + $env:PATH
} elseif (Test-Path "C:\Windows\System32\OpenSSH") {
    $env:PATH = "C:\Windows\System32\OpenSSH;" + $env:PATH
}

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$CertZipPath = if ([System.IO.Path]::IsPathRooted($CertZip)) { $CertZip } else { Join-Path $RepoRoot $CertZip }

if (-not (Test-Path $CertZipPath)) {
    throw "未找到 SSL 证书压缩包: $CertZipPath"
}

Write-Host "==> [1/3] 确保前端服务器 $FrontendHost 证书目录存在..." -ForegroundColor Cyan
ssh $FrontendHost "mkdir -p /opt/assistance-web/certs"
if ($LASTEXITCODE -ne 0) { throw "SSH 创建证书目录失败 (exit $LASTEXITCODE)" }

Write-Host "==> [2/3] 上传证书压缩包到 /opt/assistance-web/..." -ForegroundColor Cyan
scp $CertZipPath "${FrontendHost}:/opt/assistance-web/assistance.mianba.vip_nginx.zip"
if ($LASTEXITCODE -ne 0) { throw "SCP 上传证书失败 (exit $LASTEXITCODE)" }

Write-Host "==> [3/3] 远端解压证书并校验权限..." -ForegroundColor Cyan
$RemoteScript = @'
set -euo pipefail
python3 - <<'PY'
import pathlib, shutil, zipfile
dst = pathlib.Path("/opt/assistance-web/certs")
dst.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile("/opt/assistance-web/assistance.mianba.vip_nginx.zip") as z:
    for name in z.namelist():
        if name.endswith((".pem", ".key", ".crt")):
            out = dst / pathlib.Path(name).name
            with z.open(name) as src, open(out, "wb") as f:
                shutil.copyfileobj(src, f)
PY
chmod 600 /opt/assistance-web/certs/assistance.mianba.vip.key
test -f /opt/assistance-web/certs/assistance.mianba.vip_bundle.pem
test -f /opt/assistance-web/certs/assistance.mianba.vip.key
ls -la /opt/assistance-web/certs/
'@ -replace "`r", ""

$RemoteScript | ssh $FrontendHost "tr -d '\r' | bash -s"
if ($LASTEXITCODE -ne 0) { throw "远端解压或校验证书失败 (exit $LASTEXITCODE)" }

Write-Host "SSL 证书配置完成！" -ForegroundColor Green
