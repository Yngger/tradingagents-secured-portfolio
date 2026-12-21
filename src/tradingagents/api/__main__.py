"""Entry point for ``tradingagents-api``."""

from __future__ import annotations

import argparse
from dataclasses import replace

from tradingagents.api.config import ApiSettings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the TradingAgents secure API service.")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="bind port (default: 8000)")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="use the deterministic network-free runner instead of the LLM graph",
    )
    args = parser.parse_args(argv)

    try:
        settings = ApiSettings.from_env()
    except RuntimeError as exc:
        parser.error(str(exc))
    if args.demo:
        settings = replace(settings, demo_mode=True)

    import uvicorn

    from tradingagents.api.app import create_app

    uvicorn.run(create_app(settings), host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
