"""Streaming tutor events, the NOTIFY fan-out bus and the stream error path."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app.ai.agent import stage_tutor as st
from app.ai.rag.models import RetrievedChunk
from app.core.events import ChangeBus


def _chunk(text="Python lists are mutable sequences that store ordered items."):
    return RetrievedChunk(
        id="c1", document_id="d1", content=text, type="text", heading_path=["Lists"], page=1,
        rrf_score=1.0,
    )


class FakeRepo:
    def mastery(self, user_id, course_id):
        return {}

    def recent_mistakes(self, user_id, concept_id, n):
        return []


class FakeRetriever:
    def __init__(self, chunks):
        self.chunks = chunks

    def retrieve(self, course_id, query, concept_id=None):
        return self.chunks


class FakeLLM:
    def __init__(self, parts):
        self.parts, self.closed = parts, False

    async def chat(self, messages, tools=None, max_tokens=None):
        return SimpleNamespace(content="".join(self.parts))

    async def chat_stream(self, messages, tools=None, max_tokens=None):
        try:
            for p in self.parts:
                yield p
        finally:
            self.closed = True


def _tutor(chunks, parts, monkeypatch, evidence_ok=True, overlap_ok=True):
    monkeypatch.setattr(st, "assess_evidence", lambda *a, **k: (evidence_ok, 1.0))
    monkeypatch.setattr(st, "answer_has_evidence_overlap", lambda *a, **k: overlap_ok)
    llm = FakeLLM(parts)
    tutor = st.StageTutor(FakeRetriever(chunks), FakeRepo(), llm, context_max_chars=5000,
                          max_turns=4, p_threshold=0.95)
    return tutor, llm


async def _collect(tutor, message="Explain how python lists store items"):
    ctx = st.AgentContext("u", "course", "concept")
    return [e async for e in tutor.ask_events(ctx, "Lists", None, message, [])]


def test_stream_emits_deltas_then_authoritative_done(monkeypatch):
    tutor, llm = _tutor([_chunk()], ["Lists are ordered ", "[1] and also [7]."], monkeypatch)
    events = asyncio.run(_collect(tutor))
    assert [e["type"] for e in events] == ["delta", "delta", "done"]
    done = events[-1]
    assert done["mode"] == "rag" and len(done["sources"]) == 1
    assert "[7]" not in done["answer"] and "[1]" in done["answer"]  # citations sanitised
    assert llm.closed


def test_stream_matches_blocking_answer(monkeypatch):
    tutor, _ = _tutor([_chunk()], ["Lists are ordered [1]."], monkeypatch)
    ctx = st.AgentContext("u", "course", "concept")
    blocking = asyncio.run(tutor.ask(ctx, "Lists", None, "Explain how python lists store items", []))
    done = asyncio.run(_collect(tutor))[-1]
    assert (blocking.answer, blocking.mode) == (done["answer"], done["mode"])


def test_stream_abstains_without_evidence_and_never_calls_llm(monkeypatch):
    tutor, llm = _tutor([_chunk()], ["x"], monkeypatch, evidence_ok=False)
    events = asyncio.run(_collect(tutor))
    assert [e["type"] for e in events] == ["done"]
    assert events[0]["mode"] == "abstain" and events[0]["answer"] == st.NO_CONTEXT
    assert not llm.closed


def test_overlap_gate_replaces_streamed_text(monkeypatch):
    tutor, _ = _tutor([_chunk()], ["Something unrelated [1]."], monkeypatch, overlap_ok=False)
    done = asyncio.run(_collect(tutor))[-1]
    assert done["answer"] == st.NO_CONTEXT and done["sources"] == []


def test_early_close_closes_the_llm_stream(monkeypatch):
    tutor, llm = _tutor([_chunk()], ["a", "b", "c"], monkeypatch)

    async def first_only():
        ctx = st.AgentContext("u", "course", "concept")
        gen = tutor.ask_events(ctx, "Lists", None, "Explain how python lists store items", [])
        await gen.__anext__()
        await gen.aclose()  # what Starlette does when the client disconnects

    asyncio.run(first_only())
    assert llm.closed


def test_change_bus_routes_by_course_and_coalesces():
    async def run():
        bus = ChangeBus("")
        mine, other = bus.subscribe("c1"), bus.subscribe("c2")
        bus.publish("c1")
        bus.publish("c1")
        assert mine.qsize() == 1 and other.qsize() == 0
        bus.unsubscribe("c1", mine)
        bus.publish("c1")
        assert mine.qsize() == 1
        bus.publish_all()
        assert other.qsize() == 1

    asyncio.run(run())


def test_change_bus_parses_notify_payload():
    async def run():
        bus = ChangeBus("")
        bus._loop = asyncio.get_running_loop()
        q = bus.subscribe("c1")
        bus._handle(json.dumps({"course_id": "c1"}))
        await asyncio.sleep(0)
        assert q.qsize() == 1
        q.get_nowait()
        bus._handle("not json")  # unknown payload wakes everyone, never crashes
        await asyncio.sleep(0)
        assert q.qsize() == 1

    asyncio.run(run())


def test_change_bus_without_dsn_does_not_start():
    async def run():
        bus = ChangeBus("")
        bus.start(asyncio.get_running_loop())
        assert bus._thread is None and not bus.connected

    asyncio.run(run())


# ---- repository mapping (SQL itself needs a real Postgres; see README) ----------------------
class _Cur:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _Conn:
    def __init__(self, rows):
        self.rows, self.sql = list(rows), []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.sql.append(sql)
        return _Cur(self.rows.pop(0))


class _Pool:
    def __init__(self, rows):
        self.conn = _Conn(rows)

    def connection(self):
        return self.conn


def test_stage_map_bundle_uses_one_query_and_maps_rows():
    from app.repositories.learning_repo import LearningRepo

    row = {
        "course": {"id": "c", "title": "T", "language": "en", "status": "ready"},
        "concepts": [{"id": "a", "name": "A", "description": None, "order_index": 0,
                      "content_status": "ready"},
                     {"id": "b", "name": "B", "description": None, "order_index": 1,
                      "content_status": "pending"}],
        "edges": [{"cid": "b", "pid": "a"}],
        "mastery": [{"cid": "a", "p_known": 0.97, "attempts": 6, "is_mastered": True}],
        "question_counts": [{"cid": "a", "n": 8}],
        "due": ["a"],
        "placement_pending": False,
    }
    pool = _Pool([row])
    b = LearningRepo(pool).stage_map_bundle("u", "c")
    assert len(pool.conn.sql) == 1
    assert b["prerequisites"] == {"a": [], "b": ["a"]}
    assert b["mastery"] == {"a": (0.97, 6)} and b["mastered"] == {"a"}
    assert b["question_counts"] == {"a": 8} and b["due"] == ["a"]
    assert b["placement_pending"] is False


def test_stage_map_bundle_not_owned_is_not_found():
    from app.core.errors import NotFoundError
    from app.repositories.learning_repo import LearningRepo

    row = {"course": None, "concepts": [], "edges": [], "mastery": [], "question_counts": [],
           "due": [], "placement_pending": False}
    with pytest.raises(NotFoundError):
        LearningRepo(_Pool([row])).stage_map_bundle("intruder", "c")


def test_stage_map_sql_scopes_every_subselect_through_the_owner_cte():
    from app.repositories.learning_repo import LearningRepo

    sql = LearningRepo._STAGE_MAP_SQL
    assert "owner_id = %(uid)s" in sql and "join own o" in sql
    assert sql.count("join own o") >= 5

