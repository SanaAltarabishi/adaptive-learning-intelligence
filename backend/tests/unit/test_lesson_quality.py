"""The lesson must be a structured, grounded lesson - or an honestly labelled draft, never a
random paragraph presented as a lesson."""
import asyncio
import json

import pytest

from app.core.errors import LLMUnavailableError
from app.learning import lesson_service as ls

CHUNK = ("A for loop repeats a block of code once for every item of a sequence. "
         "The loop variable takes each value in turn, and the block runs until the sequence ends.")


def good_json(**over):
    data = {
        "objectives": ["Explain what a for loop does [1]", "Write a loop over a sequence"],
        "sections": [
            {"heading": "Why loops exist",
             "body": "A for loop repeats a block of code once for every item of a sequence [1]."},
            {"heading": "How the loop variable works",
             "body": "The loop variable takes each value in turn, and the block runs until the sequence ends [1]."},
        ],
        "example": {"title": "Printing items",
                    "body": "```python\nfor x in [1, 2]:\n    print(x)\n```\nThe block runs for every item [1]."},
        "common_mistake": "Forgetting that the loop variable changes on each pass [9].",
        "key_points": ["A loop repeats a block for each item [1]"],
    }
    data.update(over)
    return json.dumps(data)


class Content:
    def concept_with_owner(self, cid):
        return {"id": cid, "course_id": "course", "name": "For loops", "description": "d",
                "owner_id": "owner"}

    def concept_chunks_rich(self, cid, limit=6):
        return [{"id": "c1", "document_id": "d1", "content": CHUNK, "content_type": "text",
                 "heading_path": ["Loops"], "page": 1}]


class Learning:
    def __init__(self, existing=None):
        self.existing, self.saved = existing, []

    def get_lesson(self, user_id, cid, mode):
        return self.existing

    def save_lesson(self, user_id, cid, mode, title, content, sources, quality="structured"):
        self.saved.append({"title": title, "content": content, "sources": sources, "quality": quality})

    def concepts(self, course_id):
        return [{"id": "a", "name": "Variables"}, {"id": "k", "name": "For loops"}]

    def prerequisites(self, course_id):
        return {"k": ["a"]}


class LLM:
    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    async def generate(self, system, user, json_mode=False, max_tokens=None):
        self.prompts.append(user)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def service(learning, llm):
    return ls.LessonService(Content(), learning, llm, 6000)


def test_valid_json_becomes_a_structured_saved_lesson():
    learning, llm = Learning(), LLM([good_json()])
    out = asyncio.run(service(learning, llm).ensure_base_lesson("k"))
    assert learning.saved[0]["quality"] == "structured" and out.quality == "structured"
    text = out.content
    assert text.index("Learning objectives") < text.index("Why loops exist") < text.index("Worked example") \
        < text.index("Key takeaways")
    assert "[9]" not in text  # citation to a passage that does not exist is removed
    assert ls.extract_objectives(text)[0].startswith("Explain what a for loop does")


def test_prompt_carries_learning_path_context():
    learning, llm = Learning(), LLM([good_json()])
    asyncio.run(service(learning, llm).ensure_base_lesson("k"))
    assert "Stage 2 of 2" in llm.prompts[0] and "Variables" in llm.prompts[0]


def test_grounding_ratio_separates_on_topic_from_off_topic():
    from app.ai.rag.models import RetrievedChunk
    chunk = RetrievedChunk(id="c", document_id="d", content=CHUNK, type="text", heading_path=["Loops"],
                           page=1, rrf_score=1.0)
    good = ls.parse_lesson(good_json(), 1)
    bad = ls.parse_lesson(good_json(
        sections=[{"heading": "x", "body": "Bananas are yellow fruits that grow in warm climates worldwide."},
                  {"heading": "y", "body": "Penguins live in cold regions and swim very well in the ocean."}],
        example={"title": "t", "body": "Zebras have stripes which help them in the wild savanna."},
        objectives=["Know bananas", "Know penguins"], key_points=["Zebras have stripes"],
        common_mistake="Penguins cannot fly."), 1)
    assert ls.grounding_ratio(good, [chunk]) >= 0.35 > ls.grounding_ratio(bad, [chunk])


def test_incomplete_lesson_is_retried_then_saved_as_labelled_fallback():
    bad = json.dumps({"objectives": ["x"], "sections": []})
    learning, llm = Learning(), LLM([bad, "not json at all"])
    out = asyncio.run(service(learning, llm).ensure_base_lesson("k"))
    assert len(llm.prompts) == 2  # one retry
    assert learning.saved[0]["quality"] == "fallback" and out.quality == "fallback"
    assert "still being prepared" in out.content and "for loop" in out.content


def test_ungrounded_lesson_is_rejected():
    off_topic = good_json(sections=[
        {"heading": "Something", "body": "Bananas are yellow fruits that grow in warm climates worldwide."},
        {"heading": "Else", "body": "Penguins live in cold regions and swim very well in the ocean."}],
        example={"title": "t", "body": "Zebras have stripes which help them in the wild savanna."},
        objectives=["Know bananas", "Know penguins"], key_points=["Zebras have stripes"],
        common_mistake="Believing that penguins can fly over tall mountains.")
    learning = Learning()
    asyncio.run(service(learning, LLM([off_topic, off_topic])).ensure_base_lesson("k"))
    assert learning.saved[0]["quality"] == "fallback"


def test_existing_lesson_is_never_replaced_by_a_worse_one():
    legacy = {"title": "For loops", "content": "old text", "sources": [], "quality": "legacy"}
    learning = Learning(legacy)
    out = asyncio.run(service(learning, LLM(["junk", "junk"])).ensure_base_lesson("k"))
    assert learning.saved == [] and out.content == "old text" and out.quality == "legacy"


def test_llm_down_stores_fallback_once_and_raises_for_job_retry():
    learning = Learning()
    with pytest.raises(LLMUnavailableError):
        asyncio.run(service(learning, LLM([LLMUnavailableError("down")])).ensure_base_lesson("k"))
    assert [s["quality"] for s in learning.saved] == ["fallback"]
    learning2 = Learning({"title": "t", "content": "old", "sources": [], "quality": "legacy"})
    with pytest.raises(LLMUnavailableError):
        asyncio.run(service(learning2, LLM([LLMUnavailableError("down")])).ensure_base_lesson("k"))
    assert learning2.saved == []


def test_structured_lesson_is_not_regenerated():
    row = {"title": "t", "content": "c", "sources": [], "quality": "structured"}
    llm = LLM([])
    out = asyncio.run(service(Learning(row), llm).ensure_base_lesson("k"))
    assert out.content == "c" and llm.prompts == []



def test_prompt_demands_the_language_of_the_course_material():
    assert ls.language_of("هذا نص عربي عن الحلقات التكرارية for loop") == "Arabic"
    assert ls.language_of("A for loop repeats a block.") == "English"
    p = ls.build_user_prompt("n", None, ls._PathContext(), "ctx", "Arabic")
    assert "in Arabic" in p
