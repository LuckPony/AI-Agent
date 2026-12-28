param(
    [string]$FrontendHost = "root@106.14.143.151",
    [string]$Repo = "LuckPony/AI-Agent",
    [string]$MirrorPrefix = "https://gh-proxy.com/",
    [switch]$UseLocal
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
$TmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("dongshi-exe-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TmpDir -Force | Out-Null

try {
    $ExePath = Join-Path $TmpDir "chief-agent.exe"
    $MetaPath = Join-Path $TmpDir "latest.json"

    if ($UseLocal) {
        $LocalExe = Join-Path $RepoRoot "desktop-agent\dist\chief-agent.exe"
        if (-not (Test-Path $LocalExe)) { throw "未找到本地构建产物：$LocalExe" }
        Copy-Item $LocalExe $ExePath -Force
        $Hash = (Get-FileHash $ExePath -Algorithm SHA256).Hash.ToLower()
        $Size = (Get-Item $ExePath).Length
        $MetaObj = @{
            version = "local"
            tag = "local"
            filename = "chief-agent.exe"
            sha256 = $Hash
            size_bytes = $Size
            published_at = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
            notes = "本地同步上传最新版"
        }
        [System.IO.File]::WriteAllText($MetaPath, ($MetaObj | ConvertTo-Json -Depth 4), $utf8NoBom)
    } else {
        Write-Host "==> [1/3] 查询最新 GitHub Release ($Repo)..." -ForegroundColor Cyan
        $Releases = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases?per_page=10" -Headers @{ "User-Agent" = "Dongshi-DeployExe/1.0" }
        $Chosen = $Releases | Where-Object { -not $_.draft -and ($_.assets | Where-Object { $_.name -eq "chief-agent.exe" }) } | Select-Object -First 1
        if (-not $Chosen) { throw "未在 $Repo 找到包含 chief-agent.exe 的 Release。" }

        $ExeAsset = $Chosen.assets | Where-Object { $_.name -eq "chief-agent.exe" } | Select-Object -First 1
        $MetaAsset = $Chosen.assets | Where-Object { $_.name -eq "latest.json" } | Select-Object -First 1
        $ExeUrl = if ($MirrorPrefix) { ($MirrorPrefix.TrimEnd('/') + '/' + $ExeAsset.browser_download_url) } else { $ExeAsset.browser_download_url }

        Write-Host "==> [2/3] 拉取最新版 $($Chosen.tag_name) ($ExeUrl)..." -ForegroundColor Cyan
        try {
            Invoke-WebRequest -Uri $ExeUrl -OutFile $ExePath -UseBasicParsing
        } catch {
            Write-Host "镜像拉取失败，自动回退直连 GitHub..." -ForegroundColor Yellow
            Invoke-WebRequest -Uri $ExeAsset.browser_download_url -OutFile $ExePath -UseBasicParsing
        }

        if ($MetaAsset) {
            $MetaUrl = if ($MirrorPrefix) { ($MirrorPrefix.TrimEnd('/') + '/' + $MetaAsset.browser_download_url) } else { $MetaAsset.browser_download_url }
            try {
                Invoke-WebRequest -Uri $MetaUrl -OutFile $MetaPath -UseBasicParsing
            } catch {
                Invoke-WebRequest -Uri $MetaAsset.browser_download_url -OutFile $MetaPath -UseBasicParsing
            }
        } else {
            $Hash = (Get-FileHash $ExePath -Algorithm SHA256).Hash.ToLower()
            $MetaObj = @{
                version = ($Chosen.tag_name -replace '^desktop-v?', '')
                tag = $Chosen.tag_name
                filename = "chief-agent.exe"
                sha256 = $Hash
                size_bytes = (Get-Item $ExePath).Length
                published_at = $Chosen.published_at
                notes = [string]($Chosen.body)
            }
            [System.IO.File]::WriteAllText($MetaPath, ($MetaObj | ConvertTo-Json -Depth 4), $utf8NoBom)
        }
    }

    Write-Host "==> [3/3] 覆盖上传到 ${FrontendHost}:/opt/assistance-web/downloads/（仅保留最新版）..." -ForegroundColor Cyan
    ssh $FrontendHost "mkdir -p /opt/assistance-web/downloads"
    if ($LASTEXITCODE -ne 0) { throw "SSH 创建下载目录失败" }

    scp $ExePath "${FrontendHost}:/opt/assistance-web/downloads/chief-agent.exe.tmp"
    if ($LASTEXITCODE -ne 0) { throw "SCP 上传 chief-agent.exe 失败" }
    scp $MetaPath "${FrontendHost}:/opt/assistance-web/downloads/latest.json.tmp"
    if ($LASTEXITCODE -ne 0) { throw "SCP 上传 latest.json 失败" }

    ssh $FrontendHost "mv -f /opt/assistance-web/downloads/chief-agent.exe.tmp /opt/assistance-web/downloads/chief-agent.exe && mv -f /opt/assistance-web/downloads/latest.json.tmp /opt/assistance-web/downloads/latest.json && ls -lh /opt/assistance-web/downloads/"
    if ($LASTEXITCODE -ne 0) { throw "原子替换下载文件失败" }

    Write-Host ""
    Write-Host "同步完成！现在可直接由 106 Nginx 静态高速下载：" -ForegroundColor Green
    Write-Host "  https://assistance.mianba.vip/download/chief-agent.exe" -ForegroundColor Cyan
    Write-Host "提示：在后端环境设置 DESKTOP_RELEASE_PUBLIC_URL=https://assistance.mianba.vip/download/chief-agent.exe 后，所有下载按钮都会直接走 106 静态直链，彻底绕开 SSH 隧道！" -ForegroundColor Yellow
}
finally {
    if (Test-Path $TmpDir) { Remove-Item $TmpDir -Recurse -Force -ErrorAction SilentlyContinue }
}
