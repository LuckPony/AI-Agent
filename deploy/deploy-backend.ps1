param(
    [string]$BackendHost = "root@103.236.92.40",
    [int]$BackendPort = 37777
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
$TarPath = Join-Path $RepoRoot "assistance-backend.tar.gz"
$ComposeFile = Join-Path $PSScriptRoot "docker-compose.assistance.yml"
$EnvTemplate = Join-Path $PSScriptRoot "backend.env.prod.template"

if (-not (Test-Path $ComposeFile)) { throw "未找到 $ComposeFile" }
if (-not (Test-Path $EnvTemplate)) { throw "未找到 $EnvTemplate" }

Push-Location $RepoRoot
try {
    if (Test-Path $TarPath) { Remove-Item $TarPath -Force }
    Write-Host "==> [1/5] 打包后端代码与文档（排除 .venv/.env/缓存）..." -ForegroundColor Cyan
    tar --exclude='backend/.venv' --exclude='backend/.env' --exclude='backend/__pycache__' --exclude='backend/.pytest_cache' --exclude='backend/.mypy_cache' --exclude='backend/.ruff_cache' --exclude='**/__pycache__' -czf "assistance-backend.tar.gz" backend docs
    if ($LASTEXITCODE -ne 0) { throw "tar 打包失败 (exit $LASTEXITCODE)" }

    Write-Host "==> [2/5] 创建远端目录 /opt/assistance..." -ForegroundColor Cyan
    ssh -p $BackendPort $BackendHost "mkdir -p /opt/assistance"
    if ($LASTEXITCODE -ne 0) { throw "SSH 创建目录失败 (exit $LASTEXITCODE)" }

    Write-Host "==> [3/5] 上传后端包与部署配置到 ${BackendHost}:${BackendPort}..." -ForegroundColor Cyan
    scp -P $BackendPort $TarPath $ComposeFile $EnvTemplate "${BackendHost}:/opt/assistance/"
    if ($LASTEXITCODE -ne 0) { throw "SCP 上传失败 (exit $LASTEXITCODE)" }
}
finally {
    if (Test-Path $TarPath) { Remove-Item $TarPath -Force }
    Pop-Location
}

Write-Host "==> [4/5] 远端准备数据库/Swap/.env..." -ForegroundColor Cyan
$PrepareScript = @'
set -euo pipefail
cd /opt/assistance
sed -i 's/\r$//' docker-compose.assistance.yml backend.env.prod.template
rm -rf /opt/assistance/backend/app /opt/assistance/backend/alembic
tar -xzf assistance-backend.tar.gz
rm -f assistance-backend.tar.gz

# 1) 在现有 PG 中创建独立库 chief_of_staff 并开启 vector 扩展
docker exec mianba-postgres-1 psql -U postgres -tc "SELECT 1 FROM pg_database WHERE datname = 'chief_of_staff'" | grep -q 1 \
  || docker exec mianba-postgres-1 psql -U postgres -c "CREATE DATABASE chief_of_staff;"
docker exec mianba-postgres-1 psql -U postgres -d chief_of_staff -c "CREATE EXTENSION IF NOT EXISTS vector;"

# 2) 若无 Swap 则创建 2G Swap 防 OOM
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# 2.5) 确保持久化数据目录存在，并在重建容器前保留现有 VAPID 密钥（避免每次发版后需重绑手机推送）
mkdir -p /opt/assistance/data
if [ ! -f /opt/assistance/data/vapid_keys.json ]; then
  if docker ps -a --format '{{.Names}}' | grep -qx 'assistance-backend'; then
    docker cp assistance-backend:/app/data/vapid_keys.json /opt/assistance/data/vapid_keys.json 2>/dev/null || true
    [ -f /opt/assistance/data/vapid_keys.json ] && chmod 600 /opt/assistance/data/vapid_keys.json || true
  fi
fi

# 3) 首次初始化 /opt/assistance/backend/.env（自动读取 mianba PG/MinIO 凭据与生成强随机密钥）
if [ ! -f /opt/assistance/backend/.env ]; then
  cp backend.env.prod.template /opt/assistance/backend/.env
  python3 - <<'PY'
import pathlib, secrets, subprocess, urllib.parse

def inspect_env(container: str) -> dict[str, str]:
    out = subprocess.check_output(
        ["docker", "inspect", container, "--format", "{{range .Config.Env}}{{println .}}{{end}}"],
        text=True,
    )
    data: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip()
    return data

pg_env = inspect_env("mianba-postgres-1")
minio_env = inspect_env("mianba-minio-1")
redis_env = inspect_env("mianba-redis-1")

pg_raw = pg_env.get("POSTGRES_PASSWORD", "CHANGE_PG_PASSWORD")
pg_encoded = urllib.parse.quote(pg_raw, safe="") if pg_raw != "CHANGE_PG_PASSWORD" else pg_raw

p = pathlib.Path("/opt/assistance/backend/.env")
content = p.read_text(encoding="utf-8")
replacements = {
    "CHANGE_PG_PASSWORD": pg_encoded,
    "CHANGE_MINIO_USER": minio_env.get("MINIO_ROOT_USER", "minioadmin"),
    "CHANGE_MINIO_PASSWORD": minio_env.get("MINIO_ROOT_PASSWORD", "CHANGE_MINIO_PASSWORD"),
    "CHANGE_JWT_SECRET_KEY": secrets.token_urlsafe(32),
    "CHANGE_MASTER_ENCRYPTION_KEY": secrets.token_urlsafe(32),
    "CHANGE_MCP_AUTH_TOKEN": secrets.token_urlsafe(24),
    "CHANGE_ICS_FEED_TOKEN": secrets.token_urlsafe(24),
}
for k, v in replacements.items():
    content = content.replace(k, v)
redis_pwd = redis_env.get("REDIS_PASSWORD", "").strip()
if redis_pwd:
    redis_enc = urllib.parse.quote(redis_pwd, safe="")
    content = content.replace("REDIS_URL=redis://mianba-redis-1:6379/1", f"REDIS_URL=redis://:{redis_enc}@mianba-redis-1:6379/1")
p.write_text(content, encoding="utf-8")
PY
  echo "__ENV_INIT_REQUIRED__"
  exit 0
fi

# 3.5) 若 .env 尚未固定 VAPID 公私钥，但持久化文件已存在，则自动写入 .env 实现双保险（绝不打印私钥）
python3 - <<'PY'
import json, pathlib

env_path = pathlib.Path("/opt/assistance/backend/.env")
vapid_path = pathlib.Path("/opt/assistance/data/vapid_keys.json")
if not env_path.exists() or not vapid_path.exists():
    raise SystemExit(0)

try:
    data = json.loads(vapid_path.read_text(encoding="utf-8"))
except Exception:
    raise SystemExit(0)

pub = str(data.get("public_key") or "").strip()
priv = str(data.get("private_key") or "").strip()
if not pub or not priv:
    raise SystemExit(0)

lines = env_path.read_text(encoding="utf-8").splitlines()
has_pub = any(l.startswith("VAPID_PUBLIC_KEY=") and l.split("=", 1)[1].strip() for l in lines)
has_priv = any(l.startswith("VAPID_PRIVATE_KEY=") and l.split("=", 1)[1].strip() for l in lines)
if has_pub and has_priv:
    raise SystemExit(0)

filtered = [
    l for l in lines
    if not l.startswith("VAPID_PUBLIC_KEY=") and not l.startswith("VAPID_PRIVATE_KEY=")
]
filtered.append(f"VAPID_PUBLIC_KEY={pub}")
filtered.append(f"VAPID_PRIVATE_KEY={priv}")
env_path.write_text("\n".join(filtered) + "\n", encoding="utf-8")
print("VAPID_KEYS_SYNCED_TO_ENV=true")
PY

# 4) 检查非注释行是否仍有未替换的占位符
if grep -vE '^[[:space:]]*(#|$)' /opt/assistance/backend/.env | grep -qE "CHANGE_|请填写"; then
  echo "__ENV_INCOMPLETE__"
  grep -nE "CHANGE_|请填写" /opt/assistance/backend/.env | grep -vE '^[0-9]+:[[:space:]]*#' || true
  exit 0
fi

echo "__ENV_READY__"
'@ -replace "`r", ""

$PrepareOutput = $PrepareScript | ssh -p $BackendPort $BackendHost "tr -d '\r' | bash -s"
if ($LASTEXITCODE -ne 0) { throw "远端准备环境失败 (exit $LASTEXITCODE)" }
$PrepareOutput | ForEach-Object { Write-Host $_ }

if ($PrepareOutput -match "__ENV_INIT_REQUIRED__") {
    Write-Host ""
    Write-Host "已自动创建 /opt/assistance/backend/.env 并回填 PG/MinIO 凭据与随机安全密钥！" -ForegroundColor Yellow
    Write-Host "请 SSH 登录后端服务器补充 ADMIN_PASSWORD / LLM_API_KEY / ASR_*（可选 GITHUB_OAUTH_*），然后重新执行 make deploy-backend：" -ForegroundColor Yellow
    Write-Host "  ssh -p $BackendPort $BackendHost `"nano /opt/assistance/backend/.env`"" -ForegroundColor White
    exit 0
}

if ($PrepareOutput -match "__ENV_INCOMPLETE__") {
    Write-Host ""
    Write-Host "/opt/assistance/backend/.env 仍包含上述占位符，请补齐后重新执行 make deploy-backend。" -ForegroundColor Yellow
    exit 1
}

Write-Host "==> [5/5] 构建并启动 assistance-backend 容器与健康检查..." -ForegroundColor Cyan
$StartScript = @'
set -euo pipefail
cd /opt/assistance
docker compose -f docker-compose.assistance.yml up -d --build
echo "等待后端迁移与启动..."
for i in $(seq 1 15); do
  if curl -fsS http://127.0.0.1:23444/api/health; then
    echo ""
    echo "后端健康检查通过！"
    # 首次全新部署时触发一次公钥生成并回写至 .env（后续发版永不变更）
    curl -fsS http://127.0.0.1:23444/api/notifications/vapid-public-key >/dev/null || true
    python3 - <<'PY'
import json, pathlib
env_path = pathlib.Path("/opt/assistance/backend/.env")
vapid_path = pathlib.Path("/opt/assistance/data/vapid_keys.json")
if env_path.exists() and vapid_path.exists():
    data = json.loads(vapid_path.read_text(encoding="utf-8"))
    pub = str(data.get("public_key") or "").strip()
    priv = str(data.get("private_key") or "").strip()
    lines = env_path.read_text(encoding="utf-8").splitlines()
    has_pub = any(l.startswith("VAPID_PUBLIC_KEY=") and l.split("=", 1)[1].strip() for l in lines)
    has_priv = any(l.startswith("VAPID_PRIVATE_KEY=") and l.split("=", 1)[1].strip() for l in lines)
    if pub and priv and not (has_pub and has_priv):
        filtered = [l for l in lines if not l.startswith("VAPID_PUBLIC_KEY=") and not l.startswith("VAPID_PRIVATE_KEY=")]
        filtered.append(f"VAPID_PUBLIC_KEY={pub}")
        filtered.append(f"VAPID_PRIVATE_KEY={priv}")
        env_path.write_text("\n".join(filtered) + "\n", encoding="utf-8")
        print("VAPID_KEYS_PERSISTED_TO_ENV=true")
PY
    exit 0
  fi
  sleep 3
done
echo "健康检查超时，输出最近日志："
docker logs --tail 40 assistance-backend || true
exit 1
'@ -replace "`r", ""

$StartScript | ssh -p $BackendPort $BackendHost "tr -d '\r' | bash -s"
if ($LASTEXITCODE -ne 0) { throw "后端构建或健康检查失败 (exit $LASTEXITCODE)" }

Write-Host "后端一键部署完成！" -ForegroundColor Green
