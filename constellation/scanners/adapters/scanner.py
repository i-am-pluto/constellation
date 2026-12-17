"""Discovery entry point (see scanners/registry.py)."""

from constellation.scanners.adapters.crg import CrgScanner


def scanners():
    return [CrgScanner()]
