"""Start the Data Hunter Harness.

    python -m harness
    python -m harness --port 8787 --host 0.0.0.0
"""
from __future__ import annotations

import argparse
import os
import socket

from harness.app import create_app
from harness.clock import iso


def lan_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("DATAHUNTER_HARNESS_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("DATAHUNTER_HARNESS_PORT", "8787")))
    parser.add_argument("--workdir", default=None)
    args = parser.parse_args(argv)
    app = create_app(workdir=args.workdir)
    ip = lan_ip()
    print(f"Data Hunter Harness {iso()}", flush=True)
    print(f"This PC:  http://127.0.0.1:{args.port}", flush=True)
    print(f"Phone:    http://{ip}:{args.port}  (same Wi-Fi)", flush=True)
    print("LM Studio default: http://localhost:1234/v1  model gemma-4-12b-it-uncensored-heretic", flush=True)
    app.run(host=args.host, port=args.port, threaded=True, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
