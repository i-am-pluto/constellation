import asyncio
import threading

from constellation.sessions.broker import SessionBroker
from constellation.sessions.models import AskAnswer


def ans(q, action="accept"):
    return AskAnswer(question_id=q, action=action)


def test_register_then_resolve_from_other_thread():
    async def main():
        b = SessionBroker()
        fut = b.register("ask:j1:1")
        assert b.pending() == ["ask:j1:1"] and b.pending("j1") == ["ask:j1:1"] and b.pending("j2") == []
        t = threading.Thread(target=lambda: assert_true(b.resolve("ask:j1:1", ans("ask:j1:1"))))
        t.start()
        got = await asyncio.wait_for(fut, 2)
        t.join()
        assert got.action == "accept" and b.pending() == []

    asyncio.run(main())


def assert_true(v):
    assert v is True


def test_resolve_before_register_is_remembered():
    async def main():
        b = SessionBroker()
        assert b.resolve("ask:j1:1", ans("ask:j1:1", "reject")) is False
        fut = b.register("ask:j1:1")
        assert fut.done() and fut.result().action == "reject"
        assert b.pending() == []

    asyncio.run(main())


def test_resolve_unknown_returns_false():
    assert SessionBroker().resolve("nope", ans("nope")) is False


def test_cancelled_wait_is_clean():
    async def main():
        b = SessionBroker()
        fut = b.register("ask:j1:1")
        task = asyncio.ensure_future(asyncio.wait_for(fut, 5))
        await asyncio.sleep(0)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert fut.cancelled() and b.pending() == []
        assert b.resolve("ask:j1:1", ans("ask:j1:1")) is False  # no error on a cancelled waiter

    asyncio.run(main())
