from __future__ import annotations

import argparse

from chief_agent.tray_app import ChiefTrayApp


def main() -> None:
    parser = argparse.ArgumentParser(description="AI 首席幕僚跨设备桌面守护端")
    parser.add_argument(
        "--server",
        default=None,
        help="覆盖云端服务器地址，例如 http://127.0.0.1:8000",
    )
    args = parser.parse_args()
    app = ChiefTrayApp(server_override=args.server)
    app.run()


if __name__ == "__main__":
    main()