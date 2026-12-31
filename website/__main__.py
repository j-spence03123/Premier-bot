"""Run the squad website: ``python -m website`` (or ``python -m website --demo`` for synthetic data)."""

from __future__ import annotations

import argparse
import dataclasses
import logging

from aiohttp import web

from utils.private_files import keep_private
from website.config import CODE_DIR, demo_settings, load_site_settings
from website.demo import build_demo
from website.server import create_app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m website", description=__doc__)
    parser.add_argument("--demo", action="store_true",
                        help="build synthetic demo data in .demo/ and serve it on localhost with no sign-in")
    parser.add_argument("--demo-failed-sync", action="store_true",
                        help="with --demo, also record a failed sync to preview the stale-data notice")
    parser.add_argument("--port", type=int, default=None, help="port to listen on (default SITE_PORT or 8090)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.demo:
        settings = demo_settings(CODE_DIR / ".demo", port=args.port or 8090)
        build_demo(CODE_DIR / ".demo", failed_sync=args.demo_failed_sync)
        logging.getLogger(__name__).info("Demo with synthetic data: http://127.0.0.1:%d", settings.port)
    else:
        settings = load_site_settings()
        if args.port:
            settings = dataclasses.replace(settings, port=args.port)
    keep_private(settings.data_dir)
    web.run_app(create_app(settings), host=settings.host, port=settings.port, access_log=None)


if __name__ == "__main__":
    main()
