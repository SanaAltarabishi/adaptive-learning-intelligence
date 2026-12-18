import asyncio

from app.ai.content.checks import judge_duplicate, lexical_similarity
from app.ai.content.question_pipeline import is_good_fact
from app.ai.llm import FallbackProvider, LLMProvider, ChatReply
from app.core.errors import LLMUnavailableError


def test_unrelated_stems_not_duplicate_even_with_high_e5_cosine():
    vec = [1.0, 0.0]
    close = [0.88, 0.475]  # cosine ~0.88 (typical E5 band)
    dup, sc = judge_duplicate("What does the for loop iterate over?", vec,
                              ["Which keyword creates a function in Python?"], [close])
    assert not dup and sc["max_duplicate_similarity"] < 0.9


def test_same_question_rephrased_is_duplicate():
    vec = [1.0, 0.0]
    dup, _ = judge_duplicate("What is a variable in Python?", vec,
                             ["What is a variable in Python"], [[0.5, 0.86]])
    assert dup  # lexical >= 0.85 even though embeddings disagree


def test_no_vectors_falls_back_to_lexical():
    dup, sc = judge_duplicate("ما هو المتغير في بايثون؟", [], ["ما هو المتغير في بايثون؟"], [[]])
    assert dup and sc["max_lexical_similarity"] > 0.99
    assert lexical_similarity("alpha beta gamma", "delta epsilon zeta") < 0.1


def test_fact_filter():
    assert not is_good_fact("Figure 3: A for loop", "sentence")
    assert not is_good_fact("Chapter overview", "sentence")
    assert not is_good_fact("The following list:", "sentence")
    assert is_good_fact("A for loop repeats a block once for every item in a sequence.", "sentence")
    assert is_good_fact("x = 1", "code")


class _Bad(LLMProvider):
    async def generate(self, *a, **k): raise LLMUnavailableError("x")
    async def chat(self, *a, **k): raise LLMUnavailableError("x")
    async def chat_stream(self, *a, **k):
        raise LLMUnavailableError("x")
        yield ""
    async def aclose(self): ...


class _Good(_Bad):
    async def generate(self, *a, **k): return "ok"
    async def chat(self, *a, **k): return ChatReply("ok")


def test_fallback_goes_to_local_and_skips_failed_provider():
    fb = FallbackProvider([_Bad(), _Good()], cooldown=60)
    assert asyncio.run(fb.generate("s", "u")) == "ok"
    assert fb._down_until[0] > 0
    assert asyncio.run(fb.generate("s", "u")) == "ok"


def test_short_numeric_options_are_not_rejected_by_embeddings():
    from app.ai.content.checks import options_distinct, check_shape
    opts = ["0.1", "0.10000000000000001", "0.3", "0.30000000000000004"]
    same = [[1.0, 0.0]] * 4  # E5 would say "identical"
    assert options_distinct(opts, same, 0.95)
    assert "near_duplicate_options" not in check_shape("Which value does 0.1+0.2 print?", opts, 3)


def test_prose_options_still_checked_by_embeddings():
    from app.ai.content.checks import options_distinct
    prose = ["A loop that repeats while the condition stays true for the whole program",
             "A loop that keeps repeating while the condition remains true in the program"]
    assert not options_distinct(prose, [[1.0, 0.0], [1.0, 0.0]], 0.95)
