"""Question review page: a secondary view of the questions the session asks, with filters and accept/reject/edit via htmx."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from constellation.api.routers.onboarding import get_broker, get_event_log, get_session_jobs
from constellation.api.routers.questions import get_graph_service, get_question_service
from constellation.api.routers.sessions import AnswerBody, answer_session
from constellation.graph.service import GraphService
from constellation.questions.models import Answer, Question, QuestionStatus
from constellation.questions.service import QuestionClosed, QuestionNotFound, QuestionService

router = APIRouter()

STATUSES = ("open", "answered", "all")
TYPES = ("all", "gaps", "confirmations", "privacy", "session")


def _node_id(subject_id: str) -> str:
    """Edge ids look like `type:src>dst`; jump to the source node. Node ids pass through."""
    if ">" in subject_id:
        return subject_id.split(":", 1)[1].split(">", 1)[0]
    return subject_id


def _app_id(q: Question) -> str:
    return q.group.split("/", 1)[0]


def _kind(q: Question) -> str:
    """Session question kind (confirm_fact, free_text, privacy_grant) or '' for graph questions."""
    if not q.id.startswith("ask:"):
        return ""
    return str(q.proposed.get("_kind") or ("privacy_grant" if "source" in q.proposed else "confirm_fact"))


def _type(q: Question) -> str:
    """Filter type. A privacy question is privacy even when a session asked it."""
    if q.id.startswith("grant:") or _kind(q) == "privacy_grant":
        return "privacy"
    if q.id.startswith("ask:"):
        return "session"
    return "gaps" if q.proposed.get("mode") == "missing_edge" else "confirmations"


def _session_job(q: Question) -> str:
    job = q.proposed.get("job_id")
    return job if isinstance(job, str) and job else q.id[len("ask:"):].rsplit(":", 1)[0]


def _source(q: Question, svc: QuestionService) -> str:
    if q.status != QuestionStatus.OPEN:
        return "user"
    if q.id.startswith("ask:"):
        return "model"
    store = getattr(svc, "store", None)
    if store is not None and q.id.startswith("confirm:"):
        fact = store.get_edge(q.subject_id) if ">" in q.subject_id else store.get_node(q.subject_id)
        if fact is not None:
            return fact.source
    return "scanner"


def _proposed_text(q: Question) -> str:
    p = q.proposed
    if p.get("mode") == "missing_edge":
        return str(p["dst"]) if p.get("dst") else ""
    if isinstance(p.get("edge"), dict):
        e = p["edge"]
        return f"{e.get('type')}: {e.get('src')} > {e.get('dst')}"
    if isinstance(p.get("node"), dict):
        return str(p["node"].get("id") or p["node"].get("name") or "")
    if isinstance(p.get("source"), str):
        return f"read source {p['source']}"
    return json.dumps(p.get("props"), sort_keys=True) if p.get("props") else ""


def _edit_seed(q: Question) -> str:
    """Prefilled edit box: props for a graph confirmation, the whole proposed fact for a session one."""
    p = q.proposed
    if q.id.startswith("ask:"):
        fact = {k: v for k, v in p.items() if k in ("node", "edge")}
        return json.dumps(fact, indent=2) if fact else ""
    return json.dumps(p.get("props", {}), indent=2) if p.get("mode") == "confirm" else ""


def _view(q: Question, svc: QuestionService, show_id: str | None = None) -> dict[str, Any]:
    p = q.proposed
    mode = p.get("mode")
    suggestion = p.get("dst") if mode == "missing_edge" else None
    node = _node_id(q.subject_id)
    kind = _kind(q)
    return {"id": q.id, "text": q.text, "mode": mode, "confidence": q.confidence, "kind": kind,
            "type": _type(q), "status": q.status.value, "is_open": q.status == QuestionStatus.OPEN,
            "source": _source(q, svc), "proposed_text": _proposed_text(q), "suggestion": suggestion,
            "can_accept": mode != "missing_edge" or bool(suggestion),
            "edit_seed": _edit_seed(q), "session": q.id.startswith("ask:"),
            "session_href": f"/onboard?session={quote(_session_job(q), safe='')}" if q.id.startswith("ask:") else "",
            "graph_href": f"/graph?root={quote(_app_id(q), safe='')}&focus={quote(node, safe='')}"}


def _group_id(key: str) -> str:
    return "g-" + "".join(c if c.isalnum() or c in "_-" else "_" for c in key)


def _group_view(key: str, questions: list[Question], svc: QuestionService,
                errors: dict[str, str] | None = None) -> dict[str, Any]:
    rows = sorted(questions, key=lambda q: (q.status != QuestionStatus.OPEN, q.id))
    return {"key": key, "dom_id": _group_id(key),
            "count": sum(q.status == QuestionStatus.OPEN for q in questions),
            "questions": [{**_view(q, svc), "error": (errors or {}).get(q.id)} for q in rows]}


def _filters(status: str | None, type_: str | None) -> tuple[str, str]:
    return (status if status in STATUSES else "open"), (type_ if type_ in TYPES else "all")


def _fetch(svc: QuestionService, status: str, type_: str) -> list[Question]:
    if status == "open":
        qs = svc.list_questions(status=QuestionStatus.OPEN)
    elif status == "answered":
        qs = [q for q in svc.list_questions() if q.status != QuestionStatus.OPEN]
    else:
        qs = svc.list_questions()
    return [q for q in qs if type_ == "all" or _type(q) == type_]


def _groups(questions: list[Question], svc: QuestionService) -> list[dict[str, Any]]:
    by: dict[str, list[Question]] = {}
    for q in questions:
        by.setdefault(_app_id(q), []).append(q)
    return [_group_view(k, v, svc) for k, v in sorted(by.items())]


def _open_total(svc: QuestionService) -> int:
    return len(svc.list_questions(status=QuestionStatus.OPEN))


def _render(request: Request, name: str, ctx: dict[str, Any]) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, name, ctx)


@router.get("/questions", response_class=HTMLResponse)
def questions_page(request: Request, tools: int = 0, status: str | None = None, type: str | None = None,
                   svc: QuestionService = Depends(get_question_service)) -> HTMLResponse:
    status, type_ = _filters(status, type)
    partial = request.headers.get("HX-Request") == "true" and not request.headers.get("HX-Boosted")
    try:
        groups = _groups(_fetch(svc, status, type_), svc)
        total = _open_total(svc)
    except Exception:  # noqa: BLE001 - a failed load must show the error state, never "no questions"
        failed = {"load_failed": True, "groups": [], "total": 0, "tools": False, "status": status, "type": type_,
                  "statuses": STATUSES, "types": TYPES, "active": "/questions", "oob_total": False}
        r = _render(request, "questions/_groups.html" if partial else "questions/index.html", failed)
        r.status_code = 503
        return r
    ctx = {"groups": groups, "total": total, "tools": bool(tools), "status": status, "type": type_,
           "statuses": STATUSES, "types": TYPES, "active": "/questions", "load_failed": False}
    ctx["oob_total"] = partial
    return _render(request, "questions/_groups.html" if partial else "questions/index.html", ctx)


@router.post("/questions/regenerate", response_class=HTMLResponse)
def questions_regenerate(request: Request,
                         svc: QuestionService = Depends(get_question_service)) -> HTMLResponse:
    svc.regenerate()
    groups = _groups(_fetch(svc, "open", "all"), svc)
    return _render(request, "questions/_groups.html",
                   {"groups": groups, "total": _open_total(svc), "status": "open", "type": "all",
                    "oob_total": True})


def _parse_edit(mode: str | None, form: dict[str, str]) -> dict[str, Any]:
    raw = form.get("props", "").strip()
    props: dict[str, Any] = {}
    if raw:
        try:
            props = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ValueError(f"props is not valid JSON: {e.msg}")
        if not isinstance(props, dict):
            raise ValueError("props must be a JSON object")
    if mode == "missing_edge":
        dst = form.get("dst", "").strip()
        if not dst:
            raise ValueError("enter the node id to link to")
        return {"dst": dst, "props": props}
    return props


@router.post("/questions/answer", response_class=HTMLResponse)
async def questions_answer(request: Request, svc: QuestionService = Depends(get_question_service),
                           jobs=Depends(get_session_jobs), events=Depends(get_event_log),
                           broker=Depends(get_broker),
                           graph: GraphService = Depends(get_graph_service)) -> HTMLResponse:
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode(), keep_blank_values=True).items()}
    qid, group, action = form.get("id", ""), form.get("group", ""), form.get("action", "")
    if not qid or action not in ("accept", "reject", "edit"):
        raise HTTPException(400, "id and a valid action are required")
    status, type_ = _filters(form.get("status"), form.get("type"))
    errors: dict[str, str] = {}
    try:
        if qid.startswith("ask:"):  # session question: go through the session route so a waiting agent is released
            q = svc.get(qid)
            value: Any = None
            if _kind(q) == "free_text":
                value, action = form.get("text", "").strip(), "accept"
            elif action == "edit":
                value = _parse_edit(None, form)
            body = AnswerBody(question_id=qid, action=action, value=value, answered_by="local")
            answer_session(_session_job(q), body, jobs=jobs, events=events, broker=broker, graph=graph,
                           questions=svc)
        else:
            svc.answer(Answer(question_id=qid, action=action, answered_by="local",
                              value=_parse_edit(form.get("mode"), form) if action == "edit" else None))
    except QuestionNotFound:
        errors[qid] = "question not found"
    except QuestionClosed:
        pass  # already handled elsewhere; the refreshed group shows it answered
    except HTTPException as e:
        detail = e.detail
        if isinstance(detail, dict) and detail.get("code") == "question_closed":
            pass
        else:
            errors[qid] = str(detail.get("message", detail)) if isinstance(detail, dict) else str(detail)
    except Exception as e:  # ValueError, GraphValidationError: show inline and keep the question open
        errors[qid] = str(e)
    remaining = [q for q in _fetch(svc, status, type_) if _app_id(q) == group]
    return _render(request, "questions/_group.html", {
        "g": _group_view(group, remaining, svc, errors), "total": _open_total(svc), "oob_total": True,
        "edit_open": set(errors), "status": status, "type": type_})
