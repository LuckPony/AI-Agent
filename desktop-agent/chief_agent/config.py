from __future__ import annotations

import json
import os
import platform
import socket
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

_CONFIG_LOCK = threading.RLock()

DEFAULT_SERVER_URL = "https://assistance.mianba.vip"
AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "ChiefOfStaffDesktopAgent"


def get_app_data_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata) / "ChiefAgent"
    else:
        base = Path.home() / ".chief_agent"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_config_path() -> Path:
    return get_app_data_dir() / "config.json"


def get_audit_log_path() -> Path:
    return get_app_data_dir() / "audit.log"


def get_host_metadata() -> tuple[str, str]:
    hostname = socket.gethostname() or "Windows-PC"
    os_info = f"{platform.system()} {platform.release()} ({platform.machine()})"
    return hostname, os_info


@dataclass
class AgentConfig:
    server_url: str = DEFAULT_SERVER_URL
    device_id: str = ""
    device_name: str = ""
    device_token: str = ""
    owner_username: str = ""
    allowed_dirs: list[str] = field(default_factory=list)
    sunlogin_exe_path: str = ""

    @property
    def is_paired(self) -> bool:
        return bool(self.device_id.strip() and self.device_token.strip())

    def normalized_server_url(self) -> str:
        return (self.server_url or DEFAULT_SERVER_URL).strip().rstrip("/")

    def save(self) -> None:
        with _CONFIG_LOCK:
            path = get_config_path()
            tmp = path.with_name(f"config.{threading.get_ident()}.tmp")
            payload = json.dumps(asdict(self), ensure_ascii=False, indent=2)
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)

    @classmethod
    def load(cls) -> AgentConfig:
        path = get_config_path()
        if not path.exists():
            hostname, _ = get_host_metadata()
            cfg = cls(device_name=hostname)
            cfg.save()
            return cfg
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return cls()
            return cls(
                server_url=str(raw.get("server_url") or DEFAULT_SERVER_URL),
                device_id=str(raw.get("device_id") or ""),
                device_name=str(raw.get("device_name") or socket.gethostname()),
                device_token=str(raw.get("device_token") or ""),
                owner_username=str(raw.get("owner_username") or ""),
                allowed_dirs=[str(p) for p in (raw.get("allowed_dirs") or []) if str(p).strip()],
                sunlogin_exe_path=str(raw.get("sunlogin_exe_path") or ""),
            )
        except Exception:
            return cls(device_name=socket.gethostname())


def _get_autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    main_py = (Path(__file__).resolve().parent.parent / "main.py").resolve()
    return f'"{sys.executable}" "{main_py}"'


def is_autostart_enabled() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, AUTOSTART_VALUE_NAME)
            return bool(str(val).strip())
    except OSError:
        return False


def set_autostart_enabled(enabled: bool) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            AUTOSTART_REG_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as k:
            if enabled:
                winreg.SetValueEx(
                    k,
                    AUTOSTART_VALUE_NAME,
                    0,
                    winreg.REG_SZ,
                    _get_autostart_command(),
                )
            else:
                try:
                    winreg.DeleteValue(k, AUTOSTART_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False