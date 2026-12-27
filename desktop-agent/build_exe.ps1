[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

Push-Location $PSScriptRoot
try {
    Write-Host "==> [1/2] 安装 desktop-agent 依赖..." -ForegroundColor Cyan
    uv sync --dev
    if ($LASTEXITCODE -ne 0) { throw "uv sync 失败 (exit $LASTEXITCODE)" }

    Write-Host "==> [2/2] 使用 PyInstaller 打包单文件 Windows 托盘程序 chief-agent.exe..." -ForegroundColor Cyan
    uv run pyinstaller `
        --noconfirm `
        --clean `
        --onefile `
        --windowed `
        --name chief-agent `
        --hidden-import pystray._win32 `
        --collect-data certifi `
        main.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败 (exit $LASTEXITCODE)" }

    $ExePath = Join-Path $PSScriptRoot "dist\chief-agent.exe"
    Write-Host ""
    Write-Host "打包完成！可执行文件位置: ${ExePath}" -ForegroundColor Green
    Write-Host "本地调试可直接运行：uv run python main.py --server http://127.0.0.1:8000" -ForegroundColor Yellow
}
finally {
    Pop-Location
}