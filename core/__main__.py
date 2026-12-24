import argparse
import json
import os
import signal
from pathlib import Path

from .app import Busy, run
from .settings import schedule_enabled, snapshot_days, validate_clock
from .sources import ROOT


def main():
    p = argparse.ArgumentParser(description="Local vendor model catalog")
    commands = ["run", "daily", "serve"]
    if os.getenv("VMS_CONTAINER") != "1":
        commands.append("demo")
    p.add_argument("command", choices=commands)
    p.add_argument("--vendor")
    p.add_argument(
        "--data", type=Path, default=Path(os.getenv("VMS_DATA", ROOT / "data"))
    )
    p.add_argument("--time", default=os.getenv("VMS_TIME", "06:00"))
    p.add_argument("--port", type=int, default=os.getenv("VMS_PORT", "8765"))
    args = p.parse_args()
    try:
        validate_clock(args.time)
        snapshot_days()
        schedule = schedule_enabled()
        if not 1 <= args.port <= 65535:
            raise ValueError("VMS_PORT / --port must be from 1 to 65535")
    except ValueError as exc:
        p.error(str(exc))
    root = args.data.resolve()
    try:
        if args.command in ("serve", "demo"):
            import uvicorn

            from web.app import create_app

            demo = args.command == "demo"
            if demo:
                root = root / "demo"
                run(root, fixture=True)
            uvicorn.run(
                create_app(root, demo, args.time, schedule=schedule),
                host=os.getenv("VMS_BIND", "127.0.0.1"),
                port=args.port,
                access_log=False,
                proxy_headers=False,
            )
        else:
            if os.name != "nt":
                # The CLI runs one job. Let the current transaction finish on SIGTERM.
                signal.signal(signal.SIGTERM, lambda *_: None)
            res = run(root, args.vendor, args.command == "daily", args.time)
            print(json.dumps(res, indent=2))
            if any(v["status"] != "success" for v in res.values()):
                raise SystemExit(1)
    except Busy:
        print("Another run is active")


if __name__ == "__main__":
    main()
