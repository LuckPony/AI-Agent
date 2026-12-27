from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from chief_agent.config import get_audit_log_path

CST = timezone(timedelta(hours=8))

FORBIDDEN_WRITE_EXTENSIONS = {
    ".exe",
    ".msi",
    ".bat",
    ".cmd",
    ".ps1",
    ".psm1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".scr",
    ".com",
    ".dll",
    ".sys",
    ".sh",
    ".reg",
    ".lnk",
    ".pif",
    ".py",
    ".pyw",
    ".hta",
    ".jar",
    ".url",
    ".scf",
    ".msc",
    ".cpl",
    ".chm",
    ".inf",
}

FORBIDDEN_PATH_SEGMENTS = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    "system32",
    "syswow64",
}

TRASH_DIR_NAME = ".chief_trash"


class SandboxPolicyError(PermissionError):
    """端侧本地零信任沙箱拒绝了越权或高危请求。"""


def _normalize_roots(allowed_dirs: list[str]) -> list[Path]:
    roots: list[Path] = []
    for raw in allowed_dirs:
        cleaned = raw.strip()
        if not cleaned:
            continue
        p = Path(cleaned).expanduser().resolve(strict=False)
        if p.exists() and p.is_dir():
            roots.append(p)
    return roots


def _check_forbidden_segments(path: Path) -> None:
    lowered_parts = {part.lower() for part in path.parts}
    hit = lowered_parts & FORBIDDEN_PATH_SEGMENTS
    if hit:
        raise SandboxPolicyError(f"安全红线拦截：禁止访问敏感系统或凭据目录（{', '.join(sorted(hit))}）。")


def resolve_allowed_path(
    raw_path: str,
    allowed_dirs: list[str],
    *,
    must_exist: bool = False,
) -> tuple[Path, Path]:
    """将请求路径解析为位于已授权白名单文件夹内的规范绝对路径，返回 (目标路径, 所属根目录)。"""
    roots = _normalize_roots(allowed_dirs)
    if not roots:
        raise SandboxPolicyError(
            "电脑端尚未授权任何允许 AI 访问的文件夹。请右键桌面右下角托盘图标，点击「添加授权文件夹」。"
        )

    cleaned = (raw_path or "").strip()
    if not cleaned or cleaned in {".", "/"}:
        _check_forbidden_segments(roots[0])
        return roots[0], roots[0]

    candidate_input = Path(cleaned).expanduser()
    matched_candidates: list[tuple[Path, Path]] = []

    if candidate_input.is_absolute():
        resolved = candidate_input.resolve(strict=False)
        for root in roots:
            if resolved == root or resolved.is_relative_to(root):
                matched_candidates.append((resolved, root))
                break
    else:
        # 优先匹配以白名单目录名开头的相对路径，例如 "Experiments/train.log"
        parts = candidate_input.parts
        if parts:
            first_lower = parts[0].lower()
            for root in roots:
                if root.name.lower() == first_lower:
                    sub = Path(*parts[1:]) if len(parts) > 1 else Path(".")
                    resolved = (root / sub).resolve(strict=False)
                    if resolved == root or resolved.is_relative_to(root):
                        matched_candidates.append((resolved, root))
                        break

        if not matched_candidates:
            for root in roots:
                resolved = (root / candidate_input).resolve(strict=False)
                if resolved == root or resolved.is_relative_to(root):
                    if not must_exist or resolved.exists():
                        matched_candidates.append((resolved, root))
                        break

        if not matched_candidates and not must_exist:
            default_root = roots[0]
            resolved = (default_root / candidate_input).resolve(strict=False)
            if resolved == default_root or resolved.is_relative_to(default_root):
                matched_candidates.append((resolved, default_root))

    if not matched_candidates:
        allowed_names = "、".join(r.name for r in roots)
        raise SandboxPolicyError(
            f"安全沙箱拦截：路径「{raw_path}」不在已授权文件夹内（当前已授权：{allowed_names}）。"
        )

    target, root = matched_candidates[0]
    _check_forbidden_segments(target)

    if must_exist and not target.exists():
        raise FileNotFoundError(f"未在授权目录中找到目标：{raw_path}")

    return target, root


def validate_write_target(target: Path, root: Path) -> None:
    if target == root:
        raise SandboxPolicyError("禁止直接覆写或删除已授权的根目录本身。")
    if any(part.lower() == TRASH_DIR_NAME.lower() for part in target.parts):
        raise SandboxPolicyError("禁止直接修改隔离回收目录内的文件。")
    # Windows NTFS 会静默剥离文件名末尾的点与空格，必须先规范化再校验后缀防绕过
    normalized_name = target.name.rstrip(". ")
    if not normalized_name:
        raise SandboxPolicyError("安全红线拦截：目标文件名不合法。")
    suffix = Path(normalized_name).suffix.lower()
    if suffix in FORBIDDEN_WRITE_EXTENSIONS:
        raise SandboxPolicyError(
            f"安全红线拦截：禁止 AI 写入或修改可执行/脚本后缀文件（{suffix}）。"
        )


def append_audit(tool: str, args: dict[str, Any], *, ok: bool, detail: str = "") -> None:
    try:
        log_path = get_audit_log_path()
        safe_args = {
            k: (f"<len={len(v)}>" if k == "content" and isinstance(v, str) else v)
            for k, v in args.items()
        }
        entry = {
            "ts": datetime.now(CST).isoformat(timespec="seconds"),
            "tool": tool,
            "args": safe_args,
            "ok": ok,
            "detail": detail[:240],
        }
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass