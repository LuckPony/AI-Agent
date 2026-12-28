from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.core.storage import storage_service

logger = get_logger(__name__)

_CACHE_ROOT = Path(tempfile.gettempdir()) / "chief-agent-release-cache"
_LATEST_EXE_KEY = "desktop-agent/latest/chief-agent.exe"
_LATEST_META_KEY = "desktop-agent/latest/latest.json"
_VERSION_RE = re.compile(r'__version__\s*=\s*"([^"]+)"')
_TAG_VER_RE = re.compile(r"^(?:desktop-)?v?(\d+\.\d+\.\d+)$", re.IGNORECASE)
_bg_sync_tasks: set[asyncio.Task[None]] = set()


@dataclass
class DesktopReleaseInfo:
    available: bool
    version: str = ""
    tag: str = ""
    filename: str = "chief-agent.exe"
    size_bytes: int = 0
    sha256: str = ""
    published_at: str | None = None
    notes: str = ""
    source: str = "none"  # oss | github | storage | local | none
    asset_api_url: str = ""
    browser_download_url: str = ""
    direct_public_url: str = ""
    local_path: str = ""


_meta_cache: tuple[float, DesktopReleaseInfo] | None = None
_meta_lock = asyncio.Lock()
_download_lock = asyncio.Lock()


def parse_semver_tuple(raw: str | None) -> tuple[int, int, int]:
    cleaned = (raw or "").strip()
    m = _TAG_VER_RE.fullmatch(cleaned)
    if not m:
        return (0, 0, 0)
    parts = m.group(1).split(".")
    return (int(parts[0]), int(parts[1]), int(parts[2]))


def is_newer_version(latest: str | None, current: str | None) -> bool:
    return parse_semver_tuple(latest) > parse_semver_tuple(current)


def _github_headers(accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "Accept": accept,
        "User-Agent": "AI-Chief-of-Staff-ReleaseProxy/1.0",
    }
    token = (settings.desktop_release_github_token or settings.github_token or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _extract_version_from_tag(tag: str) -> str:
    m = _TAG_VER_RE.fullmatch(tag.strip())
    return m.group(1) if m else tag.strip().lstrip("v")


def _try_local_fallback() -> DesktopReleaseInfo:
    """本地开发兜底：若尚未推送 GitHub Release，直接复用 desktop-agent/dist/chief-agent.exe。"""
    repo_root = Path(__file__).resolve().parents[3]
    exe_path = repo_root / "desktop-agent" / "dist" / "chief-agent.exe"
    if not exe_path.exists() or not exe_path.is_file():
        return DesktopReleaseInfo(available=False)

    init_file = repo_root / "desktop-agent" / "chief_agent" / "__init__.py"
    version = "0.1.0"
    if init_file.exists():
        m = _VERSION_RE.search(init_file.read_text(encoding="utf-8", errors="ignore"))
        if m:
            version = m.group(1).strip()

    stat = exe_path.stat()
    h = hashlib.sha256()
    with exe_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)

    return DesktopReleaseInfo(
        available=True,
        version=version,
        tag=f"desktop-v{version}",
        filename=exe_path.name,
        size_bytes=stat.st_size,
        sha256=h.hexdigest(),
        published_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
        notes="本地构建产物",
        source="local",
        local_path=str(exe_path),
    )


async def _fetch_github_latest_release() -> DesktopReleaseInfo | None:
    repo = settings.desktop_release_repo.strip()
    if not repo or "/" not in repo:
        return None

    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(
                f"https://api.github.com/repos/{repo}/releases",
                params={"per_page": 10},
                headers=_github_headers(),
            )
            if resp.status_code != 200:
                logger.warning(
                    "desktop_release_github_fetch_failed",
                    repo=repo,
                    status_code=resp.status_code,
                )
                return None
            releases = resp.json()
            if not isinstance(releases, list):
                return None

            chosen: dict[str, Any] | None = None
            chosen_exe: dict[str, Any] | None = None
            chosen_meta_asset: dict[str, Any] | None = None

            for rel in releases:
                if not isinstance(rel, dict) or rel.get("draft"):
                    continue
                assets = rel.get("assets") or []
                exe_asset = next(
                    (
                        a
                        for a in assets
                        if isinstance(a, dict) and str(a.get("name") or "").endswith(".exe")
                    ),
                    None,
                )
                if exe_asset is None:
                    continue
                chosen = rel
                chosen_exe = exe_asset
                chosen_meta_asset = next(
                    (
                        a
                        for a in assets
                        if isinstance(a, dict) and str(a.get("name") or "") == "latest.json"
                    ),
                    None,
                )
                break

            if chosen is None or chosen_exe is None:
                return None

            tag = str(chosen.get("tag_name") or "").strip()
            version = _extract_version_from_tag(tag)
            sha256 = ""
            notes = str(chosen.get("body") or chosen.get("name") or "").strip()

            if chosen_meta_asset is not None:
                meta_url = str(
                    chosen_meta_asset.get("url")
                    or chosen_meta_asset.get("browser_download_url")
                    or ""
                )
                if meta_url:
                    try:
                        m_resp = await client.get(
                            meta_url,
                            headers=_github_headers("application/octet-stream"),
                        )
                        if m_resp.status_code == 200:
                            m_json = m_resp.json()
                            if isinstance(m_json, dict):
                                sha256 = str(m_json.get("sha256") or "").strip()
                                if m_json.get("version"):
                                    version = str(m_json["version"]).strip()
                                if m_json.get("notes"):
                                    notes = str(m_json["notes"]).strip()
                    except Exception as exc:
                        logger.warning("desktop_release_meta_json_failed", error=str(exc))

            return DesktopReleaseInfo(
                available=True,
                version=version,
                tag=tag or f"desktop-v{version}",
                filename=str(chosen_exe.get("name") or "chief-agent.exe"),
                size_bytes=int(chosen_exe.get("size") or 0),
                sha256=sha256,
                published_at=str(chosen.get("published_at") or "") or None,
                notes=notes[:300],
                source="github",
                asset_api_url=str(chosen_exe.get("url") or ""),
                browser_download_url=str(chosen_exe.get("browser_download_url") or ""),
            )
    except Exception as exc:
        logger.warning("desktop_release_github_error", repo=repo, error=str(exc))
        return None


def _derive_meta_url_from_public(public_url: str) -> str:
    cleaned = public_url.strip().split("?", maxsplit=1)[0]
    if "/" not in cleaned:
        return ""
    return f"{cleaned.rsplit('/', maxsplit=1)[0]}/latest.json"


def _apply_mirror_prefix(url: str) -> str:
    prefix = settings.desktop_release_mirror_prefix.strip()
    if not prefix or not url:
        return url
    if url.startswith(prefix):
        return url
    if not prefix.endswith("/"):
        prefix = f"{prefix}/"
    return f"{prefix}{url}"


async def _fetch_oss_latest_release() -> DesktopReleaseInfo | None:
    """优先从独立 OSS/CDN/R2 或前端机 Nginx /download/ 直链读取 latest.json 与最新版 exe（免走 SSH 隧道）。"""
    public_url = settings.desktop_release_public_url.strip()
    meta_url = settings.desktop_release_meta_url.strip()
    # 生产环境未显式填写 DESKTOP_RELEASE_PUBLIC_URL 时，自动探测同源前端机 /download/ 静态目录
    if not public_url and not meta_url and settings.app_env.lower() == "prod":
        fb = settings.frontend_base_url.strip().rstrip("/")
        if fb.startswith("https://") or fb.startswith("http://"):
            public_url = f"{fb}/download/chief-agent.exe"
            meta_url = f"{fb}/download/latest.json"
    if not meta_url and public_url:
        meta_url = _derive_meta_url_from_public(public_url)
    if not public_url and not meta_url:
        return None

    try:
        if meta_url:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(meta_url, params={"_t": int(time.time())})
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("version"):
                        ver = str(data["version"]).strip()
                        return DesktopReleaseInfo(
                            available=True,
                            version=ver,
                            tag=str(data.get("tag") or f"desktop-v{ver}").strip(),
                            filename=str(data.get("filename") or "chief-agent.exe").strip(),
                            size_bytes=int(data.get("size_bytes") or 0),
                            sha256=str(data.get("sha256") or "").strip(),
                            published_at=str(data.get("published_at") or "") or None,
                            notes=str(data.get("notes") or "")[:300],
                            source="oss",
                            browser_download_url=public_url,
                            direct_public_url=public_url,
                        )
    except Exception as exc:
        logger.warning("desktop_release_oss_meta_failed", error=str(exc))

    # 仅当用户显式配置了 DESKTOP_RELEASE_PUBLIC_URL 时才在 meta 失败时兜底返回；自动探测 404 时平滑回退 GitHub
    if settings.desktop_release_public_url.strip():
        return DesktopReleaseInfo(
            available=True,
            version="latest",
            tag="latest",
            filename="chief-agent.exe",
            source="oss",
            browser_download_url=public_url,
            direct_public_url=public_url,
        )
    return None


async def _fetch_storage_latest_release() -> DesktopReleaseInfo | None:
    """从内置 S3/MinIO 对象存储的固定 latest.json 兜底读取最新版本信息。"""
    if not settings.desktop_release_sync_storage:
        return None
    try:
        raw = await storage_service.download_bytes(_LATEST_META_KEY)
        data = json.loads(raw.decode("utf-8"))
        if isinstance(data, dict) and data.get("version"):
            ver = str(data["version"]).strip()
            return DesktopReleaseInfo(
                available=True,
                version=ver,
                tag=str(data.get("tag") or f"desktop-v{ver}").strip(),
                filename=str(data.get("filename") or "chief-agent.exe").strip(),
                size_bytes=int(data.get("size_bytes") or 0),
                sha256=str(data.get("sha256") or "").strip(),
                published_at=str(data.get("published_at") or "") or None,
                notes=str(data.get("notes") or "")[:300],
                source="storage",
            )
    except Exception:
        return None
    return None


async def _sync_latest_to_object_storage(info: DesktopReleaseInfo, file_path: Path) -> None:
    """覆盖写入固定对象键，确保对象存储里永远只存最新 1 个版本。"""
    if not settings.desktop_release_sync_storage:
        return
    try:
        await storage_service.put_file_at_key(
            object_key=_LATEST_EXE_KEY,
            file_path=file_path,
            content_type="application/octet-stream",
        )
        meta_bytes = json.dumps(
            {
                "version": info.version,
                "tag": info.tag,
                "filename": info.filename or "chief-agent.exe",
                "size_bytes": file_path.stat().st_size,
                "sha256": info.sha256,
                "published_at": info.published_at,
                "notes": info.notes,
            },
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8")
        await storage_service.put_bytes_at_key(
            object_key=_LATEST_META_KEY,
            data=meta_bytes,
            content_type="application/json; charset=utf-8",
        )
        logger.info("desktop_release_synced_to_storage", key=_LATEST_EXE_KEY, tag=info.tag)
    except Exception as exc:
        logger.warning("desktop_release_storage_sync_failed", error=str(exc))


def _schedule_storage_sync(info: DesktopReleaseInfo, file_path: Path) -> None:
    if not settings.desktop_release_sync_storage or info.source == "storage":
        return
    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(_sync_latest_to_object_storage(info, file_path))
        _bg_sync_tasks.add(task)
        task.add_done_callback(_bg_sync_tasks.discard)
    except RuntimeError:
        pass


async def get_latest_desktop_release(*, force_refresh: bool = False) -> DesktopReleaseInfo:
    """获取最新桌面端版本元数据（优先 OSS/CDN → GitHub Release → 内置对象存储 → 本地构建）。"""
    global _meta_cache
    now = time.monotonic()
    ttl = max(30, int(settings.desktop_release_cache_ttl_seconds))
    if not force_refresh and _meta_cache is not None and (now - _meta_cache[0]) < ttl:
        return _meta_cache[1]

    async with _meta_lock:
        now = time.monotonic()
        if not force_refresh and _meta_cache is not None and (now - _meta_cache[0]) < ttl:
            return _meta_cache[1]

        info = await _fetch_oss_latest_release()
        if info is None or not info.available:
            info = await _fetch_github_latest_release()
        if info is None or not info.available:
            info = await _fetch_storage_latest_release()
        if info is None or not info.available:
            info = _try_local_fallback()

        _meta_cache = (time.monotonic(), info)
        return info


def _prune_old_cached_releases(keep_tag: str) -> None:
    if not _CACHE_ROOT.exists():
        return
    for child in _CACHE_ROOT.iterdir():
        if child.is_dir() and child.name != keep_tag:
            shutil.rmtree(child, ignore_errors=True)


def _release_cache_paths(info: DesktopReleaseInfo) -> tuple[str, Path, Path]:
    safe_tag = re.sub(r"[^A-Za-z0-9_.-]+", "_", info.tag or info.version or "latest")
    target_dir = _CACHE_ROOT / safe_tag
    target_file = target_dir / (info.filename or "chief-agent.exe")
    return safe_tag, target_dir, target_file


def get_cached_release_exe(info: DesktopReleaseInfo) -> Path | None:
    """若安装包已在本地或服务端完整缓存，立即返回路径供零等待下载。"""
    if not info.available:
        return None
    if info.local_path:
        lp = Path(info.local_path)
        if lp.exists() and lp.is_file():
            return lp
    _, _, target_file = _release_cache_paths(info)
    if target_file.exists() and target_file.stat().st_size > 0:
        expected = int(info.size_bytes or 0)
        if expected <= 0 or target_file.stat().st_size == expected:
            return target_file
    return None


def _resolve_download_target(info: DesktopReleaseInfo) -> tuple[str, dict[str, str]]:
    if info.direct_public_url:
        return info.direct_public_url, {"User-Agent": "Dongshi-Assistant-ReleaseProxy/1.0"}
    mirror = settings.desktop_release_mirror_prefix.strip()
    if mirror and info.browser_download_url:
        return _apply_mirror_prefix(info.browser_download_url), {
            "User-Agent": "Dongshi-Assistant-ReleaseProxy/1.0"
        }
    has_token = bool((settings.desktop_release_github_token or settings.github_token).strip())
    if has_token and info.asset_api_url:
        return info.asset_api_url, _github_headers("application/octet-stream")
    url = info.browser_download_url or info.asset_api_url
    if url and "api.github.com" in url:
        return url, _github_headers("application/octet-stream")
    return url, {"User-Agent": "Dongshi-Assistant-ReleaseProxy/1.0"}


_DOWNLOAD_TIMEOUT = httpx.Timeout(connect=15.0, read=60.0, write=30.0, pool=15.0)


async def stream_and_cache_release_exe(info: DesktopReleaseInfo) -> AsyncGenerator[bytes, None]:
    """边从镜像/GitHub 拉取边实时流式吐给客户端（镜像失败自动回退直连），完成后原子校验并缓存。"""
    safe_tag, target_dir, target_file = _release_cache_paths(info)
    primary_url, primary_headers = _resolve_download_target(info)
    if not primary_url:
        raise FileNotFoundError("未找到可用的安装包下载地址。")

    candidates: list[tuple[str, dict[str, str]]] = [(primary_url, primary_headers)]
    # 若使用 GitHub 加速镜像且存在直连地址，准备一条直连兜底以防镜像波动
    if (
        settings.desktop_release_mirror_prefix.strip()
        and not info.direct_public_url
        and info.browser_download_url
        and info.browser_download_url != primary_url
    ):
        candidates.append(
            (info.browser_download_url, {"User-Agent": "Dongshi-Assistant-ReleaseProxy/1.0"})
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    part_file = target_dir / f"{target_file.name}.{os.getpid()}.{int(time.time() * 1000)}.part"
    completed = False
    last_error: Exception | None = None

    try:
        for idx, (download_url, headers) in enumerate(candidates):
            hasher = hashlib.sha256()
            emitted_any = False
            try:
                async with httpx.AsyncClient(timeout=_DOWNLOAD_TIMEOUT, follow_redirects=True) as client:
                    async with client.stream("GET", download_url, headers=headers) as resp:
                        if resp.status_code != 200:
                            raise RuntimeError(
                                f"拉取桌面端安装包失败（HTTP {resp.status_code}）。"
                            )
                        with part_file.open("wb") as out:
                            async for chunk in resp.aiter_bytes(chunk_size=128 * 1024):
                                if not chunk:
                                    continue
                                out.write(chunk)
                                hasher.update(chunk)
                                emitted_any = True
                                yield chunk

                if info.sha256 and hasher.hexdigest().lower() != info.sha256.lower():
                    part_file.unlink(missing_ok=True)
                    raise RuntimeError("桌面端安装包 SHA-256 校验不通过，已丢弃缓存。")

                os.replace(part_file, target_file)
                _prune_old_cached_releases(safe_tag)
                _schedule_storage_sync(info, target_file)
                completed = True
                logger.info(
                    "desktop_release_cached",
                    tag=info.tag,
                    size_bytes=target_file.stat().st_size,
                    via_mirror=(idx == 0 and len(candidates) > 1),
                )
                return
            except Exception as exc:
                last_error = exc
                part_file.unlink(missing_ok=True)
                if emitted_any or idx + 1 >= len(candidates):
                    raise
                logger.warning(
                    "desktop_release_mirror_fallback",
                    mirror_url=download_url,
                    error=str(exc),
                )

        if last_error is not None:
            raise last_error
    finally:
        if not completed:
            part_file.unlink(missing_ok=True)


async def ensure_cached_release_exe(info: DesktopReleaseInfo) -> Path:
    """将最新 Release 的 chief-agent.exe 缓存到服务端本地，供前端直链秒下与桌面端静默自更新。"""
    if not info.available:
        raise FileNotFoundError("当前尚未发布桌面端安装包，请先推送到 master 分支触发自动构建。")

    cached = get_cached_release_exe(info)
    if cached is not None:
        return cached

    async with _download_lock:
        cached = get_cached_release_exe(info)
        if cached is not None:
            return cached

        async for _ in stream_and_cache_release_exe(info):
            pass

        final_cached = get_cached_release_exe(info)
        if final_cached is None:
            raise RuntimeError("缓存桌面端安装包失败。")
        return final_cached
