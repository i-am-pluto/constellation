#!/usr/bin/env python3
"""Constellation command-line client: everything the UI does, from a shell, no browser (T119).

stdlib only. Base URL: --url, else $CONSTELLATION_URL, else http://127.0.0.1:8100.
Exit codes: 0 ok, 1 failure, 2 usage, 3 waiting for the user (a question needs an answer).
Text that can come from a model or a repo goes through the repo's scrub rules before it is printed.
See docs/cli.md."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterator

DEFAULT_URL = "http://127.0.0.1:8100"
DEFAULT_SAMPLE = "/repos/constellation/fixtures/sample-app"
LOW = 0.7  # same threshold as the Graph page (low_confidence flag comes from the server)
OK, FAIL, USAGE, WAITING = 0, 1, 2, 3
END_STATES = ("completed", "partial", "failed", "interrupted")


# ------------------------------------------------------------------ scrub
def _load_scrub():
    path = Path(__file__).resolve().parent.parent / "constellation" / "connectors" / "scrub.py"
    try:  # load the file directly: no package import, no dependencies
        spec = importlib.util.spec_from_file_location("_cs_scrub", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["_cs_scrub"] = mod  # dataclass/typing helpers want the module registered
        spec.loader.exec_module(mod)
        return mod.scrub
    except Exception:  # standalone copy of dev/cs.py: keep a minimal fallback
        rules = [(re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED:token]"),
                 (re.compile(r"(?i)\b([a-z0-9_.-]*(?:password|secret|token|api[_-]?key|credential)[a-z0-9_.-]*)(\s*[:=]\s*)\S+"),
                  r"\1\2[REDACTED:secret]"),
                 (re.compile(r"\b[A-Za-z0-9+/_-]{40,}={0,2}"), "[REDACTED:token]")]

        def fallback(text: str) -> str:
            for pat, repl in rules:
                text = pat.sub(repl, text)
            return text
        return fallback


_scrub = _load_scrub()


def scrub(v: Any) -> Any:
    if isinstance(v, str):
        return _scrub(v)
    if isinstance(v, dict):
        return {k: scrub(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [scrub(x) for x in v]
    return v


def clip(s: Any, n: int = 160) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "..."


# ------------------------------------------------------------------ http
class CliError(Exception):
    def __init__(self, message: str, code: int = FAIL, data: Any = None):
        super().__init__(message)
        self.code, self.data = code, data


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def url(self, path: str, **params: Any) -> str:
        q = {k: v for k, v in params.items() if v is not None}
        return self.base + path + ("?" + urllib.parse.urlencode(q) if q else "")

    def call(self, method: str, path: str, body: Any = None, timeout: float = 30, **params: Any) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url(path, **params), data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise CliError(f"{method} {path}: HTTP {e.code}: {_detail(e.read())}", data={"status": e.code}) from None
        except (urllib.error.URLError, OSError) as e:
            raise CliError(f"cannot reach {self.base}: {getattr(e, 'reason', e)}") from None
        return json.loads(raw) if raw else None

    def events(self, job: str, after: int, timeout: float) -> Iterator[tuple[str, dict]]:
        """Yield (event type, parsed data) from the SSE stream; ends after `event: end`."""
        req = urllib.request.Request(self.url(f"/api/sessions/{job}/events", after=after),
                                     headers={"Accept": "text/event-stream"})
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            raise CliError(f"events: HTTP {e.code}: {_detail(e.read())}") from None
        except (urllib.error.URLError, OSError) as e:
            raise CliError(f"cannot reach {self.base}: {getattr(e, 'reason', e)}") from None
        with resp:
            ev, data = None, []
            while True:
                try:
                    raw = resp.readline()
                except (TimeoutError, OSError):
                    raise TimeoutError from None
                if not raw:
                    return
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line == "":
                    if ev is not None:
                        yield ev, (json.loads("".join(data)) if data else {})
                        if ev == "end":
                            return
                    ev, data = None, []
                elif line.startswith(":"):
                    continue
                elif line.startswith("event:"):
                    ev = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].lstrip())


def _detail(raw: bytes) -> str:
    try:
        d = json.loads(raw).get("detail", raw.decode())
    except Exception:
        return clip(raw.decode("utf-8", "replace"))
    if isinstance(d, dict):
        return f"{d.get('code', '')}: {d.get('message', '')}".strip(": ")
    return clip(d if isinstance(d, str) else json.dumps(d))


def q(s: str) -> str:
    return urllib.parse.quote(s, safe=":@")


# ------------------------------------------------------------------ output
class Out:
    def __init__(self, as_json: bool):
        self.json = as_json
        self.lines: list[str] = []

    def line(self, s: str = "") -> None:
        if not self.json:
            print(s)

    def result(self, data: Any) -> None:
        if self.json:
            print(json.dumps(scrub(data), indent=2, default=str))


def app_id(name: str) -> str:
    return name if ":" in name else f"application:{name}"


def fmt_conf(c: Any) -> str:
    return "?" if c is None else f"{float(c):.2f}"


# ------------------------------------------------------------------ gaps / graph
def compute_gaps(cl: Client, app: str, depth: int = 2) -> dict[str, Any]:
    """The Graph page's Show gaps set: nodes with open questions about them, or low confidence (plus low edges)."""
    g = cl.call("GET", "/api/graph", root=app, depth=depth)
    qs = cl.call("GET", "/api/questions", group=app, status="open")
    by_subject: dict[str, list[str]] = {}
    for qq in qs:
        by_subject.setdefault(qq["subject_id"], []).append(qq["id"])
    nodes, edges = [], []
    for kind, items, out in (("node", g["nodes"], nodes), ("edge", g["edges"], edges)):
        for el in items:
            d = el["data"]
            open_q = by_subject.get(d["id"], [])
            n = len(open_q) or (1 if d.get("low_confidence") else 0)
            if n:
                out.append({"kind": kind, "id": d["id"], "type": d.get("type"), "label": d.get("label"),
                            "gaps": n, "confidence": d.get("confidence"), "low": bool(d.get("low_confidence")),
                            "locked": d.get("locked"), "question_ids": open_q})
    in_graph = {x["id"] for x in nodes + edges}
    outside = [qq for qq in qs if qq["subject_id"] not in in_graph]
    return {"app": app, "depth": depth, "gap_count": len(nodes), "gap_nodes": nodes, "low_edges": edges,
            "total_gaps": sum(x["gaps"] for x in nodes + edges), "open_questions": qs,
            "questions_outside_graph": [x["id"] for x in outside]}


def print_gaps(out: Out, gp: dict[str, Any]) -> None:
    out.line(f"Gaps ({gp['gap_count']}) for {gp['app']}   [total open gaps incl. edges: {gp['total_gaps']}]")
    for x in gp["gap_nodes"]:
        qids = ", ".join(x["question_ids"]) or "(low confidence, no question)"
        out.line(f"  node {x['id']}  ({x['gaps']})  conf={fmt_conf(x['confidence'])}  question: {qids}")
    for x in gp["low_edges"]:
        qids = ", ".join(x["question_ids"]) or "(no question)"
        out.line(f"  edge {x['id']}  conf={fmt_conf(x['confidence'])} LOW  question: {qids}")
    if gp["questions_outside_graph"]:
        out.line("  open questions about items outside this depth: " + ", ".join(gp["questions_outside_graph"]))
    if not gp["gap_nodes"] and not gp["low_edges"]:
        out.line("  none")


def cmd_graph(cl: Client, a, out: Out) -> int:
    app = app_id(a.app)
    g = cl.call("GET", "/api/graph", root=app, depth=a.depth)
    res = {"app": app, "depth": a.depth, "nodes": [e["data"] for e in g["nodes"]], "edges": [e["data"] for e in g["edges"]]}
    out.result(res)
    out.line(f"Graph {app} depth={a.depth}: {len(res['nodes'])} nodes, {len(res['edges'])} edges")
    by_type: dict[str, list[dict]] = {}
    for n in res["nodes"]:
        by_type.setdefault(n["type"], []).append(n)
    for t in sorted(by_type):
        out.line(f"{t} ({len(by_type[t])})")
        for n in sorted(by_type[t], key=lambda x: x["id"]):
            flags = (" locked" if n.get("locked") else "") + (" LOW" if n.get("low_confidence") else "")
            out.line(f"  {n['id']}  \"{clip(n['label'], 60)}\"  conf={fmt_conf(n['confidence'])}  src={n['provenance']}{flags}")
    if res["edges"]:
        out.line("edges")
        for e in sorted(res["edges"], key=lambda x: (x["type"], x["source"])):
            flags = (" locked" if e.get("locked") else "") + (" LOW" if e.get("low_confidence") else "")
            out.line(f"  {e['source']} -[{e['type']}]-> {e['target']}  conf={fmt_conf(e['confidence'])}  src={e['provenance']}{flags}")
    return OK


def cmd_gaps(cl: Client, a, out: Out) -> int:
    t0 = time.monotonic()
    gp = compute_gaps(cl, app_id(a.app), a.depth)
    gp["elapsed_s"] = round(time.monotonic() - t0, 3)
    out.result(gp)
    print_gaps(out, gp)
    out.line(f"elapsed: {gp['elapsed_s']:.2f}s")
    return OK


# ------------------------------------------------------------------ sessions
def event_summary(etype: str, p: dict) -> str:
    if etype == "state":
        return p.get("status", "")
    if etype == "layer":
        c = ",".join(f"{k}={v}" for k, v in (p.get("counts") or {}).items() if not isinstance(v, (dict, list)))
        return f"{p.get('name')} {p.get('status')} {c}".strip()
    if etype == "message":
        return f"{p.get('role')}: {clip(p.get('text', ''))}"
    if etype == "message_delta":
        return clip(p.get("text", ""))
    if etype == "user_message":
        return f"user: {clip(p.get('text', ''))}"
    if etype == "turn":
        return f"turn {p.get('state')} {p.get('n')}"
    if etype == "tool":
        return f"{p.get('name')}: {clip(p.get('summary', ''))}"
    if etype == "question":
        return (f"{p.get('question_id')} [{p.get('kind')}] {clip(p.get('text', ''))}"
                + (f" proposed={clip(json.dumps(p.get('proposed')), 100)}" if p.get("proposed") else ""))
    if etype == "answer":
        return f"{p.get('question_id')} {p.get('action')}"
    if etype == "proposal":
        return f"{p.get('id')} [{p.get('kind')}] {clip(p.get('reason', ''))}"
    if etype == "proposal_decided":
        return f"{p.get('id')} {p.get('status')}"
    if etype == "graph_change":
        return (f"{p.get('action')} {p.get('target_kind')} {p.get('target_id')} conf={fmt_conf(p.get('confidence'))}"
                f" src={p.get('source')}")
    if etype == "error":
        return f"{p.get('code')}: {clip(p.get('message', ''))}"
    return clip(json.dumps(p))


def print_event(out: Out, etype: str, data: dict) -> None:
    if etype == "end":
        out.line("end")
        return
    out.line(f"{data.get('seq', 0):>4} {etype:<12} {scrub(event_summary(etype, data.get('payload', {})))}")


def open_questions_of(cl: Client, job: str) -> list[dict]:
    return cl.call("GET", f"/api/sessions/{job}").get("questions", [])


def print_open_question(out: Out, q: dict) -> None:
    proposed = q.get("proposed") or {}
    extra = f" proposed={clip(json.dumps(proposed), 100)}" if proposed else ""
    out.line(f"     question     {q['id']}  {scrub(clip(q.get('text', '')))}{extra}")


def _open_question(cl: Client, job: str, handled: set[str]) -> dict | None:
    for q in open_questions_of(cl, job):
        if q["id"] not in handled:
            return q
    return None


def watch_job(cl: Client, job: str, out: Out, *, after: int = 0, until_wait: bool = False, timeout: float = 600,
              on_question=None) -> dict[str, Any]:
    """Print events. Returns {"end": reason, "events": [...], "question": q|None}; reason is end|question|timeout.

    Onboarding never emits a `question` event: `--until-wait` polls the session view and stops when an open
    question needs an answer. on_question(q) may answer it and return True to keep watching."""
    deadline = time.monotonic() + timeout
    seen: list[dict] = []
    handled: set[str] = set()

    def check_wait() -> dict[str, Any] | None:
        if not until_wait:
            return None
        while True:
            q = _open_question(cl, job, handled)
            if q is None:
                return None
            if on_question is not None and on_question(q):
                handled.add(q["id"])
                continue
            return {"end": "question", "events": seen, "question": q}

    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return {"end": "timeout", "events": seen, "question": None}
        stop = check_wait()
        if stop is not None:
            return stop
        try:
            read_timeout = min(left, 0.5) if until_wait else min(left, 30)
            for etype, data in cl.events(job, after, timeout=read_timeout):
                if etype == "end":
                    print_event(out, etype, data)
                    stop = check_wait()
                    if stop is not None:
                        return stop
                    return {"end": "end", "events": seen, "question": None}
                seen.append({"type": etype, **data})
                after = max(after, data.get("seq", after))
                print_event(out, etype, data)
                stop = check_wait()
                if stop is not None:
                    return stop
                if time.monotonic() >= deadline:
                    return {"end": "timeout", "events": seen, "question": None}
        except TimeoutError:
            continue  # idle read timeout: loop re-checks the deadline and reconnects from `after`
        # stream closed without `end` (server restart): reconnect from the last seq
        time.sleep(0.5)


def job_exit(status: str, waiting: bool) -> int:
    if waiting:
        return WAITING
    return OK if status in ("completed", "partial") else FAIL


def print_status(out: Out, v: dict) -> None:
    out.line(f"job {v['id']}  state={v['status']}  app={v.get('subject_id')}  last_seq={v.get('last_seq')}")
    for s in v.get("steps", []):
        c = {k: x for k, x in (s.get("counts") or {}).items() if not isinstance(x, (dict, list))}
        cs = " ".join(f"{k}={x}" for k, x in c.items() if k != "agent_run_id")
        err = f"  error_code={s['error_code']}" if s.get("error_code") else ""
        out.line(f"  layer {s['name']:<18} {s['status']:<10} {cs}{err}")
        if s.get("error"):
            out.line(f"    error: {scrub(clip(s['error'], 200))}")
    if v.get("error"):
        out.line(f"  job error: {scrub(clip(v['error'], 200))}")
    qs = v.get("questions", [])
    out.line(f"  open questions: {len(qs)}")
    for x in qs:
        out.line(f"    {x['id']}  {scrub(clip(x['text']))}")


def cmd_health(cl: Client, a, out: Out) -> int:
    res: dict[str, Any] = {"url": cl.base}
    try:
        res["app"] = cl.call("GET", "/api/health", timeout=10)
    except CliError as e:
        out.result({**res, "app": "down", "error": str(e)})
        out.line(f"app: DOWN ({e})")
        return FAIL
    try:  # migrations: the registry tables only exist once migrations ran, and the route reads them
        types = cl.call("GET", "/api/edge-types")
        res["migrations"] = {"ok": bool(types), "edge_types": len(types)}
    except CliError as e:
        res["migrations"] = {"ok": False, "error": str(e)}
    model: dict[str, Any] = {"status": "unknown", "detail": "no session has run layer 2 yet"}
    try:  # no model endpoint exists: read the newest layer-2 outcome from past sessions
        for j in cl.call("GET", "/api/sessions", limit=20):
            l2 = next((s for s in j.get("steps", []) if s["name"] == "layer2_infer"), None)
            if not l2 or l2["status"] in ("pending", "running"):
                continue
            if l2["status"] == "succeeded":
                model = {"status": "ok", "detail": f"layer 2 succeeded in session {j['id']}"}
            elif l2.get("error_code") == "harness_not_ready":
                model = {"status": "missing", "detail": scrub(clip(l2.get("error") or "harness is not ready", 160))}
            elif l2.get("error_code") == "no_model_credentials":
                model = {"status": "missing", "detail": "no model credentials configured (layer 2 is skipped)"}
            else:
                model = {"status": "failing", "detail": scrub(clip(l2.get("error") or l2["status"], 160))}
            break
    except CliError as e:
        model = {"status": "unknown", "detail": str(e)}
    res["model_access"] = model
    out.result(res)
    out.line(f"app: up ({cl.base})")
    m = res["migrations"]
    out.line("migrations: " + (f"ok ({m['edge_types']} edge types)" if m["ok"] else f"FAILED ({m.get('error', 'no edge types')})"))
    out.line(f"model access: {model['status']} - {model['detail']}")
    return OK if m["ok"] else FAIL


def cmd_start(cl: Client, a, out: Out) -> int:
    body: dict[str, Any] = {"name": a.name, "path": a.path}
    if a.private_source:
        body["private_sources"] = a.private_source
    r = cl.call("POST", "/api/sessions", body)
    out.result(r)
    out.line(f"job_id: {r['job_id']}")
    out.line(f"application_id: {r['application_id']}")
    return OK


def cmd_watch(cl: Client, a, out: Out) -> int:
    try:
        w = watch_job(cl, a.job, out, after=a.after, until_wait=a.until_wait, timeout=a.timeout)
    except KeyboardInterrupt:
        return FAIL
    v = cl.call("GET", f"/api/sessions/{a.job}")
    for q in v.get("questions", []):
        print_open_question(out, q)
    out.result({"watch": w["end"], "job": v})
    out.line(f"result: {w['end']}  state={v['status']}  open questions={len(v['questions'])}")
    if w["end"] == "timeout":
        out.line("timed out waiting")
        return WAITING if v.get("questions") else FAIL
    return job_exit(v["status"], bool(v.get("questions")))


def cmd_status(cl: Client, a, out: Out) -> int:
    v = cl.call("GET", f"/api/sessions/{a.job}")
    out.result(v)
    print_status(out, v)
    return job_exit(v["status"], bool(v.get("questions")))


def question_kind(proposed: dict) -> str:
    if proposed.get("mode"):
        return str(proposed["mode"])
    if isinstance(proposed.get("node"), dict):
        return "node"
    if isinstance(proposed.get("edge"), dict):
        return "edge"
    if proposed.get("grant"):
        return "grant"
    return str(proposed.get("_kind") or "fact")


def cmd_questions(cl: Client, a, out: Out) -> int:
    if a.job:
        qs = [x for x in open_questions_of(cl, a.job)] if a.status == "open" else [
            x for x in cl.call("GET", "/api/questions", status=a.status) if x["id"].startswith(f"ask:{a.job}:")]
    else:
        qs = cl.call("GET", "/api/questions", group=app_id(a.app) if a.app else None, status=a.status)
    out.result(qs)
    out.line(f"{len(qs)} {a.status} question(s)")
    for x in qs:
        out.line(f"  {x['id']}  [{question_kind(x.get('proposed') or {})}]"
                 f"  {scrub(clip(x['text']))}")
        if x.get("proposed"):
            out.line(f"      proposed: {scrub(clip(json.dumps(x['proposed']), 140))}  conf={fmt_conf(x.get('confidence'))}")
    return OK


def do_answer(cl: Client, qid: str, action: str, value: Any, by: str = "local") -> dict:
    body: dict[str, Any] = {"action": action, "answered_by": by}
    if value is not None:
        body["value"] = value
    if qid.startswith("ask:"):
        parts = qid.split(":")
        if len(parts) < 3:
            raise CliError(f"bad session question id {qid!r}", USAGE)
        return {"question": cl.call("POST", f"/api/sessions/{parts[1]}/answer", {"question_id": qid, **body}), "target": None}
    return cl.call("POST", f"/api/questions/{q(qid)}/answer", body)


def parse_answer_args(a) -> tuple[str, Any]:
    action = a.action or ("accept" if a.text is not None else None)
    if action is None:
        raise CliError("give accept|reject|edit, or --text TEXT", USAGE)
    value: Any = a.text
    if a.value is not None:
        try:
            value = json.loads(a.value)
        except json.JSONDecodeError as e:
            raise CliError(f"--value is not valid JSON: {e}", USAGE) from None
    if action == "edit" and value is None:
        raise CliError("edit needs --value JSON (or --text)", USAGE)
    return action, value


def cmd_answer(cl: Client, a, out: Out) -> int:
    action, value = parse_answer_args(a)
    r = do_answer(cl, a.question_id, action, value, a.by)
    out.result(r)
    qq = r["question"]
    out.line(f"answered {qq['id']}: {action} -> question status={qq['status']}")
    if r.get("target"):
        t = r["target"]
        out.line(f"  target {t.get('id')} conf={fmt_conf(t.get('confidence'))} locked={t.get('locked')}")
    return OK


def cmd_resume(cl: Client, a, out: Out) -> int:
    r = cl.call("POST", f"/api/sessions/{a.job}/resume")
    out.result(r)
    out.line(f"resumed job {r['job_id']}")
    return OK


# ------------------------------------------------------------------ fix-gap
def target_of(cl: Client, qq: dict, value: Any = None) -> tuple[str, str, dict | None]:
    """(kind, id, current record) of what the question is about: its subject, or the edge a gap would add."""
    p = qq.get("proposed") or {}
    sid = qq["subject_id"]
    if p.get("mode") == "missing_edge":
        dst = (value.get("dst") if isinstance(value, dict) else None) or p.get("dst")
        if dst:
            src, d = (dst, sid) if p.get("direction") == "in" else (sid, dst)
            eid = f"{p['edge_type']}:{src}>{d}"
            return "edge", eid, _get_or_none(cl, f"/api/edges/{q(eid)}")
    elif isinstance(p.get("edge"), dict):
        e = p["edge"]
        eid = f"{e['type']}:{e['src']}>{e['dst']}"
        return "edge", eid, _get_or_none(cl, f"/api/edges/{q(eid)}")
    node = _get_or_none(cl, f"/api/nodes/{q(sid)}")
    if node is not None:
        return "node", sid, node
    edge = _get_or_none(cl, f"/api/edges/{q(sid)}")
    return ("edge" if edge is not None else "node"), sid, edge


def _get_or_none(cl: Client, path: str) -> dict | None:
    try:
        return cl.call("GET", path)
    except CliError as e:
        if (e.data or {}).get("status") == 404:
            return None
        raise


def find_question(cl: Client, qid: str) -> dict:
    if qid.startswith("ask:"):
        for x in open_questions_of(cl, qid.split(":")[1]):
            if x["id"] == qid:
                return x
    else:
        for x in cl.call("GET", "/api/questions", status="open"):
            if x["id"] == qid:
                return x
    raise CliError(f"no open question {qid}")


def cmd_fix_gap(cl: Client, a, out: Out) -> int:
    action, value = parse_answer_args(a)
    t0 = time.monotonic()
    qq = find_question(cl, a.question_id)
    app = app_id(a.app) if a.app else (qq["group"].split("/")[0] if qq["group"].startswith("application:") else None)
    if app is None:
        app = next((x["id"] for x in cl.call("GET", "/api/nodes", type="application")), qq["subject_id"])
    kind, tid, rec_before = target_of(cl, qq, value)
    gp_before = compute_gaps(cl, app, a.depth)
    r = do_answer(cl, a.question_id, action, value, a.by)
    rec_after = _get_or_none(cl, f"/api/{kind}s/{q(tid)}")
    gp_after = compute_gaps(cl, app, a.depth)
    dropped = gp_after["total_gaps"] < gp_before["total_gaps"]
    res = {"question_id": a.question_id, "action": action, "target": {"kind": kind, "id": tid},
           "before": {"confidence": (rec_before or {}).get("confidence"), "exists": rec_before is not None,
                      "total_gaps": gp_before["total_gaps"], "gap_count": gp_before["gap_count"]},
           "after": {"confidence": (rec_after or {}).get("confidence"), "exists": rec_after is not None,
                     "locked": (rec_after or {}).get("locked"),
                     "total_gaps": gp_after["total_gaps"], "gap_count": gp_after["gap_count"]},
           "gap_count_dropped": dropped, "question_status": r["question"]["status"],
           "elapsed_s": round(time.monotonic() - t0, 3)}
    out.result(res)
    out.line(f"fix-gap {a.question_id}: {action} -> question {res['question_status']}")
    b, af = res["before"], res["after"]
    out.line(f"  {kind} {tid}: confidence {fmt_conf(b['confidence']) if b['exists'] else 'absent'}"
             f" -> {fmt_conf(af['confidence']) if af['exists'] else 'absent'}  locked={af['locked']}")
    out.line(f"  gaps for {app}: {b['total_gaps']} -> {af['total_gaps']}  "
             f"(nodes with gaps {b['gap_count']} -> {af['gap_count']})  dropped: {'yes' if dropped else 'NO'}")
    out.line(f"elapsed: {res['elapsed_s']:.2f}s")
    return OK if dropped else FAIL


# ------------------------------------------------------------------ transcripts
def print_transcript(out: Out, rows: list[dict], label: str) -> None:
    out.line(f"{label}: {len(rows)} row(s)")
    for r in rows:
        c = r.get("content")
        text = c.get("text") if isinstance(c, dict) and "text" in c else json.dumps(c, default=str)
        out.line(f"  {r['seq']:>3} {r['role']:<10} {scrub(clip(text, 200))}")


def cmd_transcript(cl: Client, a, out: Out) -> int:
    rows = scrub(cl.call("GET", f"/api/agents/runs/{q(a.run_id)}/transcript"))
    out.result(rows)
    print_transcript(out, rows, f"run {a.run_id}")
    return OK


def cmd_job_transcript(cl: Client, a, out: Out) -> int:
    v = cl.call("GET", f"/api/sessions/{a.job}")
    rid = next((s["counts"].get("agent_run_id") for s in v["steps"] if s["name"] == "layer2_infer"), None)
    if not rid:
        out.result({"job": a.job, "run_id": None, "rows": []})
        out.line(f"job {a.job} has no agent run (layer 2 did not start; see `status`)")
        return OK
    rows = scrub(cl.call("GET", f"/api/agents/runs/{rid}/transcript"))
    out.result({"job": a.job, "run_id": rid, "rows": rows})
    print_transcript(out, rows, f"job {a.job} run {rid}")
    return OK


# ------------------------------------------------------------------ verify
def cmd_verify(cl: Client, a, out: Out) -> int:
    app = app_id(a.app)
    name = app.split(":", 1)[1]
    path = a.path or DEFAULT_SAMPLE
    r = cl.call("POST", "/api/sessions", {"name": name, "path": path})
    job = r["job_id"]
    out.line(f"verify: started job {job} on {path}")
    w = watch_job(cl, job, out, timeout=a.timeout)
    v = cl.call("GET", f"/api/sessions/{job}")
    auto: list[str] = []
    if a.auto_accept:
        for q in list(v.get("questions", [])):
            proposed = q.get("proposed") or {}
            if not (isinstance(proposed.get("node"), dict) or isinstance(proposed.get("edge"), dict)):
                continue
            out.line(f"      >>> AUTO-ACCEPT (unattended, --auto-accept; not a human answer): {q['id']}")
            do_answer(cl, q["id"], "accept", None)
            auto.append(q["id"])
        if auto:
            v = cl.call("GET", f"/api/sessions/{job}")
    out.line("")
    print_status(out, v)
    gp = compute_gaps(cl, app, a.depth)
    out.line("")
    print_gaps(out, gp)
    open_qs = v.get("questions", [])
    waiting = bool(open_qs)
    if waiting:
        out.line("")
        out.line("WAITING FOR USER: answer with:")
        for x in open_qs:
            out.line(f"  dev/cs.py answer {x['id']} accept     # {scrub(clip(x['text'], 100))}")
        out.line(f"  then: dev/cs.py watch {job}")
    code = job_exit(v["status"], waiting)
    if w["end"] == "timeout" and code == OK:
        code = FAIL
    out.line(f"verify result: {'WAITING' if code == WAITING else 'OK' if code == OK else 'FAILED'}"
             f" (state={v['status']}, auto-accepted={len(auto)})")
    out.result({"job": v, "gaps": gp, "auto_accepted": auto, "auto_accept_mode": a.auto_accept, "exit": code})
    return code


# ------------------------------------------------------------------ parser
class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # argparse exits 2 already; keep it quiet and consistent
        self.print_usage(sys.stderr)
        sys.stderr.write(f"cs.py: error: {message}\n")
        raise SystemExit(USAGE)


def build_parser() -> argparse.ArgumentParser:
    p = Parser(prog="cs.py", description="Constellation CLI: everything the UI does, without a browser.")
    p.add_argument("--url", help="app base URL (default $CONSTELLATION_URL or " + DEFAULT_URL + ")")
    p.add_argument("--json", action="store_true", help="print full JSON instead of text")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=Parser)

    def add(name: str, fn, help: str):
        sp = sub.add_parser(name, help=help)
        sp.set_defaults(fn=fn)
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print full JSON")
        return sp

    add("health", cmd_health, "app up, migrations, model access")
    sp = add("start", cmd_start, "start an onboarding session")
    sp.add_argument("name"); sp.add_argument("path")
    sp.add_argument("--private-source", action="append", metavar="X", help="private source to ask about (repeatable)")
    sp = add("watch", cmd_watch, "stream a session's events")
    sp.add_argument("job"); sp.add_argument("--after", type=int, default=0)
    sp.add_argument("--until-wait", action="store_true", help="stop (exit 3) at an open question")
    sp.add_argument("--timeout", type=float, default=600)
    sp = add("status", cmd_status, "state, layers, open questions of a session")
    sp.add_argument("job")
    sp = add("questions", cmd_questions, "list questions")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--job"); g.add_argument("--app")
    sp.add_argument("--status", default="open", choices=["open", "answered", "dismissed"])
    sp = add("answer", cmd_answer, "answer a question")
    answer_args(sp)
    sp = add("resume", cmd_resume, "resume an interrupted session")
    sp.add_argument("job")
    sp = add("graph", cmd_graph, "ASCII outline of the graph around an application")
    sp.add_argument("app"); sp.add_argument("--depth", type=int, default=2)
    sp = add("gaps", cmd_gaps, "gaps: what Show gaps lists, with node and question ids")
    sp.add_argument("app"); sp.add_argument("--depth", type=int, default=2)
    sp = add("fix-gap", cmd_fix_gap, "answer a gap question, then show before/after confidence and gap count")
    answer_args(sp)
    sp.add_argument("--app", help="application to count gaps for (default: from the question group)")
    sp.add_argument("--depth", type=int, default=2)
    sp = add("transcript", cmd_transcript, "agent run transcript")
    sp.add_argument("run_id")
    sp = add("job-transcript", cmd_job_transcript, "agent transcript of a session's layer 2 run")
    sp.add_argument("job")
    sp = add("verify", cmd_verify, "end to end smoke: start, watch, report layers, gaps")
    sp.add_argument("app", help="application name (sample-app) or id (application:sample-app)")
    sp.add_argument("path", nargs="?", help="default " + DEFAULT_SAMPLE)
    sp.add_argument("--auto-accept", action="store_true",
                    help="accept confirm_fact questions so an unattended run finishes (labelled in the output)")
    sp.add_argument("--timeout", type=float, default=600); sp.add_argument("--depth", type=int, default=2)
    return p


def answer_args(sp) -> None:
    sp.add_argument("question_id")
    sp.add_argument("action", nargs="?", choices=["accept", "reject", "edit"])
    sp.add_argument("--text", help="free_text answer (action defaults to accept)")
    sp.add_argument("--value", help="JSON value, e.g. an edit '{\"dst\": \"connector:x\"}'")
    sp.add_argument("--by", default="local", help="answered_by (default local)")


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    a.json = getattr(a, "json", False) or "--json" in (argv if argv is not None else sys.argv[1:])
    cl = Client(a.url or os.environ.get("CONSTELLATION_URL") or DEFAULT_URL)
    out = Out(a.json)
    try:
        return a.fn(cl, a, out)
    except CliError as e:
        print(f"error: {scrub(str(e))}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        return FAIL


if __name__ == "__main__":
    sys.exit(main())
