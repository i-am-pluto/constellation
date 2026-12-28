import psycopg

from constellation.graph.model.migrate import discover, run_migrations


def test_runner_applies_all_numbered_files_and_is_idempotent(db_url):
    names = [n for _v, n, _p in discover()]
    assert "001_graph.sql" in names and "002_scan_state.sql" in names
    assert run_migrations(db_url) == []  # already applied by fixture
    with psycopg.connect(db_url) as c:
        applied = {r[0] for r in c.execute("SELECT name FROM schema_migrations")}
        assert set(names) <= applied
        assert c.execute("SELECT to_regclass('scan_state')").fetchone()[0] is not None
