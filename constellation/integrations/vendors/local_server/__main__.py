"""python -m constellation.integrations.vendors.local_server <family> [<family> ...]: serve those tools over stdio."""

import sys

from constellation.integrations.vendors.local_server.server import build_server


def main() -> None:
    build_server(sys.argv[1:]).run("stdio")


if __name__ == "__main__":
    main()
