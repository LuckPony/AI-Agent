param(
    [string]$FrontendHost = "root@106.14.143.151"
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
$FrontendDir = Join-Path $RepoRoot "frontend"
$TarPath = Join-Path $RepoRoot "assistance-dist.tar.gz"
$TunnelFile = Join-Path $PSScriptRoot "assistance-backend-tunnel.service"
$NginxFile = Join-Path $PSScriptRoot "assistance.mianba.vip.conf"

if (-not (Test-Path $TunnelFile)) { throw "未找到 $TunnelFile" }
if (-not (Test-Path $NginxFile)) { throw "未找到 $NginxFile" }

Write-Host "==> [1/5] 检查前端服务器 $FrontendHost SSL 证书..." -ForegroundColor Cyan
$CertCheck = ssh $FrontendHost "test -f /opt/assistance-web/certs/assistance.mianba.vip_bundle.pem && test -f /opt/assistance-web/certs/assistance.mianba.vip.key && echo OK || echo MISSING"
if ($LASTEXITCODE -ne 0) { throw "SSH 检查证书失败 (exit $LASTEXITCODE)" }
if (($CertCheck | Out-String).Trim() -ne "OK") {
    Write-Host "未检测到远端证书，自动调用 deploy-certs.ps1 上传并解压..." -ForegroundColor Yellow
    & (Join-Path $PSScriptRoot "deploy-certs.ps1") -FrontendHost $FrontendHost
}

Write-Host "==> [2/5] 本地构建前端生产包..." -ForegroundColor Cyan
Push-Location $FrontendDir
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "前端构建失败 (exit $LASTEXITCODE)" }
}
finally {
    Pop-Location
}

Push-Location $RepoRoot
try {
    if (Test-Path $TarPath) { Remove-Item $TarPath -Force }
    Write-Host "==> [3/5] 打包 frontend/dist..." -ForegroundColor Cyan
    tar -C "frontend/dist" -czf "assistance-dist.tar.gz" .
    if ($LASTEXITCODE -ne 0) { throw "tar 打包前端产物失败 (exit $LASTEXITCODE)" }

    Write-Host "==> [4/5] 上传前端产物、SSH 隧道服务与 Nginx 配置..." -ForegroundColor Cyan
    ssh $FrontendHost "mkdir -p /opt/assistance-web/current /opt/assistance-web/certs /opt/assistance-web/downloads"
    if ($LASTEXITCODE -ne 0) { throw "SSH 创建前端目录失败 (exit $LASTEXITCODE)" }

    scp $TarPath "${FrontendHost}:/opt/assistance-web/assistance-dist.tar.gz"
    if ($LASTEXITCODE -ne 0) { throw "SCP 上传前端包失败 (exit $LASTEXITCODE)" }

    scp $TunnelFile "${FrontendHost}:/etc/systemd/system/assistance-backend-tunnel.service"
    if ($LASTEXITCODE -ne 0) { throw "SCP 上传隧道 service 失败 (exit $LASTEXITCODE)" }

    scp $NginxFile "${FrontendHost}:/etc/nginx/conf.d/assistance.mianba.vip.conf"
    if ($LASTEXITCODE -ne 0) { throw "SCP 上传 Nginx 配置失败 (exit $LASTEXITCODE)" }
}
finally {
    if (Test-Path $TarPath) { Remove-Item $TarPath -Force }
    Pop-Location
}

Write-Host "==> [5/5] 解压前端、重启隧道、校验并重载 Nginx..." -ForegroundColor Cyan
$RemoteScript = @'
set -euo pipefail
sed -i 's/\r$//' /etc/systemd/system/assistance-backend-tunnel.service /etc/nginx/conf.d/assistance.mianba.vip.conf

rm -rf /opt/assistance-web/staging /opt/assistance-web/prev
mkdir -p /opt/assistance-web/staging
tar -xzf /opt/assistance-web/assistance-dist.tar.gz -C /opt/assistance-web/staging
rm -f /opt/assistance-web/assistance-dist.tar.gz
if [ -d /opt/assistance-web/current ]; then
  mv /opt/assistance-web/current /opt/assistance-web/prev
fi
mv /opt/assistance-web/staging /opt/assistance-web/current
rm -rf /opt/assistance-web/prev

systemctl daemon-reload
systemctl enable --now assistance-backend-tunnel.service
systemctl restart assistance-backend-tunnel.service
sleep 2

nginx -t
systemctl reload nginx

echo "--- 隧道健康检测 (127.0.0.1:23444) ---"
if curl -fsS http://127.0.0.1:23444/api/health; then
  echo ""
else
  echo "提示：隧道已启动，但后端暂未响应。请确认已执行 make deploy-backend 并通过健康检查。"
fi

echo "--- 公网 HTTPS 检测 (https://assistance.mianba.vip/api/health) ---"
if curl -fsS https://assistance.mianba.vip/api/health; then
  echo ""
else
  echo "提示：请确认 DNS 已将 assistance.mianba.vip 解析到 106.14.143.151 且后端已就绪。"
fi
'@ -replace "`r", ""

$RemoteScript | ssh $FrontendHost "tr -d '\r' | bash -s"
if ($LASTEXITCODE -ne 0) { throw "远端部署前端或重载 Nginx 失败 (exit $LASTEXITCODE)" }

Write-Host "前端一键部署完成！" -ForegroundColor Green
