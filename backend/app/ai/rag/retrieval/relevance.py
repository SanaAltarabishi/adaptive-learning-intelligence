"""Calibrated RAG relevance gate, bilingual term normalization, follow-up query
contextualization, and post-generation evidence overlap checks."""

import re
import unicodedata
from app.ai.rag.models import RetrievedChunk

STOPWORDS = frozenset(
    "a an the is are was were be been being of to in on for and or but if then else "
    "with without by from as at it its this that these those what which who whom how why "
    "when where does do did can could should would will shall may might must i you we they "
    "he she me my your our their them his her us not no yes please explain tell give show "
    "about example examples code between difference use using used make like also just more "
    "some any into out up over than so such very again another one two "
    "ما هي هو في من على إلى عن أو هل كيف لماذا أين متى كم هذا هذه ذلك تلك التي الذي "
    "اشرح وضح اعطني مثال أمثلة الفرق بين مع بدون منفضلك".split()
)

FOLLOWUP_RE = re.compile(
    r"(another example|one more example|more examples?|tell me more|"
    r"explain (it|that|this)( again| more| further| simpler)?|explain again|"
    r"explain (it )?(more )?simply|simpler|in simple terms|why did you use|"
    r"why (is|was) my answer|why (is|was) (it|that) (wrong|incorrect|correct)|"
    r"why does (this|that|it)|what does (that|this|it) mean|"
    r"difference between|practice question|quiz me|elaborate|go deeper|"
    r"can you repeat|\boption [a-d]\b|my answer|that example|this example|"
    r"\bhints?\b|help me|i'?m stuck|\bstuck\b|don'?t (understand|get)|confus|"
    r"break (it|this) down|step by step|not sure|"
    r"مثال آخر|اشرح أكثر|ببساطة|لماذا إجابتي|تلميح|لا أفهم)"
)


def _normalize_arabic(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        ch
        for ch in unicodedata.normalize("NFD", text)
        if unicodedata.category(ch) != "Mn"
    )
    return (
        text.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )


def stem(tok: str) -> str:
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 5 and tok.endswith("sses"):
        tok = tok[:-2]
    elif len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        tok = tok[:-1]
    if len(tok) > 5 and tok.endswith("ing"):
        tok = tok[:-3]
    elif len(tok) > 4 and tok.endswith("ed"):
        tok = tok[:-2]
    return tok


def tokenize(text: str) -> list[str]:
    norm = _normalize_arabic(text.lower())
    return re.findall(r"[a-z_][a-z0-9_]*|\d+|[\u0600-\u06FF]+", norm)


def content_terms(text: str) -> list[str]:
    return [stem(t) for t in tokenize(text) if t not in STOPWORDS and len(t) > 1]


def is_followup_phrase(text: str) -> bool:
    return bool(FOLLOWUP_RE.search(" ".join((text or "").lower().split())))


def contextualize_query(
    message: str,
    history: list[dict[str, str]],
    stage_name: str = "",
    active_question_stem: str = "",
) -> str:
    """Anchor vague follow-ups ('Give me another example', 'Explain simply') to the stage
    and prior conversation topic so retrieval does not search on stop-words alone."""
    msg = (message or "").strip()
    if not is_followup_phrase(msg) and len(content_terms(msg)) >= 2:
        return msg
    anchor = ""
    for turn in reversed(history or []):
        if turn.get("role") == "user":
            candidate = str(turn.get("content", "")).strip()
            if (
                candidate
                and not is_followup_phrase(candidate)
                and len(content_terms(candidate)) >= 2
            ):
                anchor = candidate[:180]
                break
    parts = [p for p in (stage_name, anchor, active_question_stem[:160], msg) if p]
    return " ".join(parts).strip()


def _cross_lingual(text: str, chunks: list[RetrievedChunk]) -> bool:
    """Detect Arabic text evaluated against entirely non-Arabic evidence."""
    arabic = re.compile(r"[\u0600-\u06FF]")

    if not arabic.search(text or ""):
        return False

    return not any(
        arabic.search(" ".join(c.heading_path) + " " + c.content) for c in chunks
    )


def assess_evidence(
    query: str,
    chunks: list[RetrievedChunk],
    *,
    min_coverage: float = 0.35,
    min_rerank_score: float = -2.0,
) -> tuple[bool, float]:
    """Calibrated relevance gate."""

    if not chunks:
        return False, 0.0

    # Keep the CrossEncoder relevance check active.
    ce_scores = [
        c.cross_encoder_score for c in chunks if c.cross_encoder_score is not None
    ]

    if ce_scores and max(ce_scores) < min_rerank_score:
        return False, 0.0

    # Arabic query + non-Arabic evidence:
    # lexical overlap is not a reliable relevance signal.
    if _cross_lingual(query, chunks):
        return True, 1.0

    q_terms = set(content_terms(query))

    if not q_terms:
        return True, 1.0

    seen: set[str] = set()

    for c in chunks:
        seen |= set(content_terms(" ".join(c.heading_path) + " " + c.content))

    coverage = len(q_terms & seen) / len(q_terms)

    return coverage >= min_coverage, coverage


def answer_has_evidence_overlap(
    answer: str,
    chunks: list[RetrievedChunk],
    min_overlap: int = 2,
) -> bool:
    """Post-generation evidence overlap check."""

    if not chunks:
        return False

    # Arabic answer over non-Arabic evidence:
    # lexical overlap cannot reliably measure semantic grounding.
    if _cross_lingual(answer, chunks):
        return True

    evidence_vocab: set[str] = set()

    for c in chunks:
        evidence_vocab |= set(content_terms(" ".join(c.heading_path) + " " + c.content))

    if not evidence_vocab:
        return True

    overlap = len(set(content_terms(answer)) & evidence_vocab)

    return overlap >= min(min_overlap, len(evidence_vocab))
