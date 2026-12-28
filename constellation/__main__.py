"""`python -m constellation` runs the API server."""

from __future__ import annotations

import argparse

from constellation.shared.config import get_settings


def main(argv: list[str] | None = None) -> None:
    s = get_settings()
    p = argparse.ArgumentParser(prog="constellation", description="Constellation API server")
    p.add_argument("--host", default=s.host)
    p.add_argument("--port", type=int, default=s.port)
    args = p.parse_args(argv)

    import uvicorn

    uvicorn.run("constellation.api.app:create_app", factory=True, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
