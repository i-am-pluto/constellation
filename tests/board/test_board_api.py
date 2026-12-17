from concurrent.futures import ThreadPoolExecutor


def mk(client, key="k1", **kw):
    body = {"title": "Fix flaky test", "source": "agent:triage", "dedupe_key": key,
            "linked": ["application:pay"], **kw}
    return client.post("/api/tasks", json=body)


def move(client, tid, to, expected, **kw):
    return client.patch(f"/api/tasks/{tid}", json={"status": to, "expected_status": expected, **kw})


def test_create_and_dedupe(client, seeded):
    r = mk(client)
    assert r.status_code == 201
    t = r.json()
    assert t["status"] == "todo" and t["application_id"] == "application:pay" and t["created"] is True
    assert t["id"].startswith("task:")
    r2 = mk(client)
    assert r2.status_code == 200 and r2.json()["id"] == t["id"] and r2.json()["created"] is False
    assert len(client.get("/api/tasks").json()) == 1
    assert seeded.get_node(t["id"]).type.value == "task"


def test_create_validation(client):
    assert client.post("/api/tasks", json={"title": "", "source": "x", "dedupe_key": "k"}).status_code == 422
    assert mk(client, linked=["application:nope"]).status_code == 422
    assert mk(client, key="k2", linked=["connector:tracker"]).status_code == 422
    assert mk(client, key="k3", tracker_id="application:pay").status_code == 422


def test_tracker_edge_and_repo_link(client, seeded):
    t = mk(client, tracker_id="connector:tracker", linked=["application:pay", "repository:mono"]).json()
    assert t["repository_id"] == "repository:mono"
    edges = seeded.list_edges(src=t["id"])
    assert sorted((e.type.value, e.dst) for e in edges) == [
        ("concerns", "application:pay"), ("concerns", "repository:mono"), ("tracked_in", "connector:tracker")]
    assert [x["id"] for x in client.get("/api/tasks", params={"app": "repository:mono"}).json()] == [t["id"]]


def test_evidence_scrubbed_and_capped(client):
    ev = "password=hunter2hunter2 token: abcd1234 " + "x" * 10000
    t = mk(client, evidence=ev).json()
    assert "hunter2" not in t["evidence"] and "REDACTED" in t["evidence"]
    assert len(t["evidence"]) <= 4000


def test_happy_path_transitions(client):
    tid = mk(client).json()["id"]
    path = ["todo", "approved", "in_progress", "mr_raised", "testing", "merged", "uat", "prod"]
    for a, b in zip(path, path[1:]):
        r = move(client, tid, b, a)
        assert r.status_code == 200 and r.json()["status"] == b
    assert move(client, tid, "rejected", "prod", reason="x").status_code == 422


def test_invalid_transition(client):
    tid = mk(client).json()["id"]
    assert move(client, tid, "merged", "todo").status_code == 422
    assert client.get(f"/api/tasks/{tid}").json()["status"] == "todo"


def test_reject_needs_reason_and_suppresses_key(client):
    tid = mk(client).json()["id"]
    assert move(client, tid, "rejected", "todo").status_code == 422
    assert move(client, tid, "rejected", "todo", reason="  ").status_code == 422
    r = move(client, tid, "rejected", "todo", reason="not worth it")
    assert r.status_code == 200 and r.json()["rejection_reason"] == "not worth it"
    again = mk(client)
    assert again.status_code == 200 and again.json()["status"] == "rejected" and again.json()["created"] is False
    assert move(client, tid, "todo", "rejected").status_code == 422  # terminal


def test_compare_and_set_conflict(client):
    tid = mk(client).json()["id"]
    assert move(client, tid, "approved", "todo").status_code == 200
    r = move(client, tid, "rejected", "todo", reason="late")
    assert r.status_code == 409
    assert client.get(f"/api/tasks/{tid}").json()["status"] == "approved"


def test_concurrent_moves_one_wins(client):
    tid = mk(client).json()["id"]
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda _: move(client, tid, "approved", "todo").status_code, range(8)))
    assert codes.count(200) == 1 and codes.count(409) == 7


def test_concurrent_create_one_task(client):
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda _: mk(client, key="race").status_code, range(8)))
    assert codes.count(201) == 1 and codes.count(200) == 7


def test_filters_and_board(client):
    a = mk(client, key="a").json()["id"]
    mk(client, key="b", linked=["repository:mono"])
    move(client, a, "approved", "todo")
    assert [t["id"] for t in client.get("/api/tasks", params={"status": "approved"}).json()] == [a]
    assert len(client.get("/api/tasks", params={"app": "application:pay"}).json()) == 1
    cols = client.get("/api/tasks/board").json()["columns"]
    assert list(cols) == ["todo", "approved", "in_progress", "mr_raised", "testing", "merged", "uat", "prod", "rejected"]
    assert len(cols["todo"]) == 1 and len(cols["approved"]) == 1
    assert client.get("/api/tasks", params={"status": "bogus"}).status_code == 422


def test_not_found_and_events(client, seeded):
    assert client.get("/api/tasks/task:missing").status_code == 404
    assert move(client, "task:missing", "approved", "todo").status_code == 404
    tid = mk(client).json()["id"]
    move(client, tid, "approved", "todo")
    assert [e.action for e in seeded.events(target_id=tid)] == ["create", "update"]
