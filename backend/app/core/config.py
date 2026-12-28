from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    app_env: str = "dev"
    log_level: str = "INFO"
    log_json: bool = False

    # LLM 配置（OpenAI 兼容）
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_fast_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.2
    llm_context_window: int = 32768
    token_watermark_warn_ratio: float = 0.75

    # Embedding & ASR 语音转写配置（未单独配置时自动复用 LLM_BASE_URL / LLM_API_KEY）
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    asr_base_url: str = ""
    asr_api_key: str = ""
    asr_model: str = "whisper-1"
    asr_language: str = "zh"

    # 数据库与中间件
    database_url: str = "postgresql+asyncpg://postgres:123456@127.0.0.1:5432/chief_of_staff"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # MCP Streamable HTTP 服务地址与共享 Bearer Token
    mcp_auth_token: str = "dev-mcp-bearer-token-please-change"
    mcp_calendar_url: str = "http://127.0.0.1:8001/mcp"
    mcp_knowledge_url: str = "http://127.0.0.1:8002/mcp"
    mcp_workspace_url: str = "http://127.0.0.1:8003/mcp"
    mcp_device_url: str = "http://127.0.0.1:8004/mcp"
    mcp_auto_fallback_local: bool = True
    voice_inline_fallback: bool = True

    # V3b 工作区证据拉取与会前简报配置（只读，真实令牌仅放 .env）
    github_token: str = ""
    github_default_repo: str = ""
    notion_token: str = ""
    workspace_local_roots: str = ""
    briefing_window_min_minutes: int = 30
    briefing_window_max_minutes: int = 65

    # GitHub OAuth App 一键跳转授权配置（在 GitHub Developer Settings -> OAuth Apps 创建）
    github_oauth_client_id: str = ""
    github_oauth_client_secret: str = ""
    github_oauth_redirect_uri: str = "http://localhost:8080/api/settings/oauth/github/callback"
    frontend_base_url: str = "http://localhost:8080"

    # V3c 跨设备只读巡检与受限白名单启动配置（部署至台式机时改 DEVICE_MCP_HOST 为 Tailscale IP）
    device_mcp_host: str = "127.0.0.1"
    # 格式：alias1=D:\logs\train.log;alias2=D:\logs\eval.log
    device_experiment_logs: str = ""
    device_default_log_alias: str = ""
    sunlogin_exe_path: str = ""

    # 桌面端自动发版与高速下载配置（支持 OSS/R2/CDN 直链或 GitHub 镜像加速，仅保留最新版本）
    desktop_release_repo: str = "LuckPony/AI-Agent"
    desktop_release_github_token: str = ""
    desktop_release_cache_ttl_seconds: int = 180
    desktop_release_public_url: str = ""
    desktop_release_meta_url: str = ""
    desktop_release_mirror_prefix: str = "https://gh-proxy.com/"
    desktop_release_sync_storage: bool = True

    # V4 个人带宽容量（Capacity）阈值配置
    daily_capacity_minutes: int = 480
    capacity_overload_warn_ratio: float = 0.85

    # Phase A 多租户主加密密钥（生产请配置 32+ 字符随机值）
    master_encryption_key: str = ""

    # MinIO 对象存储
    minio_endpoint: str = "127.0.0.1:9000"
    minio_public_endpoint: str = "127.0.0.1:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin_change_me"
    minio_bucket: str = "chief-of-staff-media"
    minio_secure: bool = False
    minio_public_secure: bool | None = None

    # 单用户 JWT 鉴权 & 独立 .ics 日历订阅令牌
    jwt_secret_key: str = "dev-insecure-secret-key-please-change-in-production-32chars"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 10080
    admin_username: str = "admin"
    admin_password: str = "admin_dev_pass"
    admin_password_hash: str = ""
    ics_feed_token: str = "dev-ics-feed-token-please-change"

    # 定时调度与多通道兜底推送（可选填写，未填自动跳过不报错）
    enable_scheduler: bool = True
    nightly_rollover_hour: int = 21
    nightly_rollover_minute: int = 30
    feishu_webhook_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_to: str = ""

    # Web Push (VAPID) 后台锁屏通知配置（留空时自动生成并持久化至 backend/data/vapid_keys.json）
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@assistance.mianba.vip"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def workspace_local_root_paths(self) -> list[Path]:
        raw = self.workspace_local_roots.strip()
        if not raw:
            default_docs = (BACKEND_ROOT.parent / "docs").resolve()
            return [default_docs]
        parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
        return [Path(p).expanduser().resolve() for p in parts]

    @property
    def device_experiment_log_map(self) -> dict[str, Path]:
        """解析注册的设备日志别名白名单（仅用 ; 或 , 分隔，兼容 Windows 盘符冒号）。"""
        raw = self.device_experiment_logs.strip()
        mapping: dict[str, Path] = {}
        if not raw:
            return mapping
        for entry in raw.replace(",", ";").split(";"):
            cleaned = entry.strip()
            if not cleaned or "=" not in cleaned:
                continue
            alias, path_str = cleaned.split("=", maxsplit=1)
            alias_clean = alias.strip()
            path_clean = path_str.strip()
            if alias_clean and path_clean:
                mapping[alias_clean] = Path(path_clean).expanduser().resolve()
        return mapping


settings = Settings()