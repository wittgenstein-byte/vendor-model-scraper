import argparse
import json
import os
from pathlib import Path

from .app import Busy, run
from .sources import ROOT


def main():
    p = argparse.ArgumentParser(description="Local vendor model catalog")
    p.add_argument("command", choices=["run", "daily", "serve", "demo"])
    p.add_argument("--vendor")
    p.add_argument(
        "--data", type=Path, default=Path(os.getenv("VMS_DATA", ROOT / "data"))
    )
    p.add_argument("--time", default=os.getenv("VMS_TIME", "06:00"))
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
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
                create_app(root, demo, args.time),
                host="127.0.0.1",
                port=args.port,
                access_log=False,
            )
        else:
            res = run(root, args.vendor, args.command == "daily", args.time)
            print(json.dumps(res, indent=2))
            if any(v["status"] != "success" for v in res.values()):
                raise SystemExit(1)
    except Busy:
        print("Another run is active")


if __name__ == "__main__":
    main()
