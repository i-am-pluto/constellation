"""The code_facts of one file: symbol, import, call, route and http_call, keyed to the Repository."""

from __future__ import annotations

from constellation.graph.model.models import CodeFact
from constellation.graph.scanners.treesitter.models import FileFacts

CONF_FACT = 0.95
CONF_CALL = 0.90


def code_facts(repo_id: str, path: str, lang: str | None, source: str, ff: FileFacts) -> list[CodeFact]:
    def fact(kind: str, key: str, conf: float, props: dict) -> CodeFact:
        return CodeFact(repo_id=repo_id, kind=kind, key=key, path=path, confidence=conf, source=source, props=props)

    out: list[CodeFact] = []
    for s in ff.symbols:
        out.append(fact("symbol", f"{path}::{s['qualname']}", CONF_FACT,
                        {"name": s["name"], "qualname": s["qualname"], "symbol_kind": s["symbol_kind"],
                         "line": s["line"], "language": lang}))
    for i in ff.imports:
        out.append(fact("import", f"{path}::{i['module']}", CONF_FACT,
                        {"module": i["module"], "line": i["line"], "language": lang}))
    for c in _first_calls(ff):
        out.append(fact("call", f"{path}::{c['caller']}->{c['callee']}", CONF_CALL,
                        {"caller": c["caller"], "callee": c["callee"], "line": c["line"], "language": lang}))
    for r in ff.routes:
        out.append(fact("route", f"{r['method']} {r['route']}::{path}", CONF_FACT,
                        {"method": r["method"], "route": r["route"], "handler": r["handler"],
                         "line": r["line"], "language": lang}))
    for h in ff.http_calls:
        out.append(fact("http_call", f"{h['method']} {h['url']}::{path}:{h['line']}", CONF_FACT,
                        {"method": h["method"], "url": h["url"], "caller": h["caller"],
                         "line": h["line"], "language": lang}))
    return out


def _first_calls(ff: FileFacts) -> list[dict]:
    """One call per (caller, callee), the first occurrence."""
    first: dict[tuple[str, str], dict] = {}
    for c in ff.calls:
        first.setdefault((c["caller"], c["callee"]), c)
    return list(first.values())
