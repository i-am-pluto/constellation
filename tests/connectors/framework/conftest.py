from __future__ import annotations

from pathlib import Path

import pytest

PLUGIN_SRC = '''
from constellation.connectors.base import SubtypePlugin
from constellation.connectors.categories.logs_search.interface import LogsSearch


class Dummy(SubtypePlugin, LogsSearch):
    category = "logs_search"
    subtype = "dummy"

    def search(self, scope, query, since=None, until=None, limit=100):
        return [{"q": query, "index": scope.get("index"), "ref": self.endpoint_ref}]

    def raw_query(self, body):
        return {"echo": body}
'''

FREEFORM_SRC = '''
from constellation.connectors.base import SubtypePlugin


class Free(SubtypePlugin):
    category = "brand_new_cat"
    subtype = "thing"
'''


@pytest.fixture
def plugins_dir(tmp_path: Path) -> Path:
    root = tmp_path / "plugins"
    d = root / "logs_search" / "dummy"
    (d / "scripts").mkdir(parents=True)
    (d / "plugin.py").write_text(PLUGIN_SRC)
    (d / "SKILL.md").write_text("subtype skill")
    (d / "scripts" / "hello.py").write_text("import os,sys\nprint('hi', sys.argv[1:], os.environ['CONSTELLATION_SCOPE'])\nprint('contact bob@example.org')\n")
    (tmp_path / "secret.py").write_text("print('escaped')")
    f = root / "brand_new_cat" / "thing"
    f.mkdir(parents=True)
    (f / "plugin.py").write_text(FREEFORM_SRC)
    (f / "SKILL.md").write_text("x")
    return root
