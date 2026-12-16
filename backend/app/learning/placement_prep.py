"""Starts (or resumes) the generation of the placement-test questions of a course.

Idempotent: the chosen concepts are stored once, concepts that already have enough questions are
skipped, and the job queue keeps one active job per concept. Safe to call after every retry."""

import logging

from app.learning.placement import QUESTIONS_PER_CONCEPT, select_concepts
from app.repositories.jobs_repo import PRIORITY_QUESTIONS

log = logging.getLogger(__name__)


def prepare_placement(content, jobs, course_id: str, order: list[str]) -> list[str]:
    """`order` = concept ids in topological order. Returns the concepts of the test (empty when
    the course is too small for one)."""
    chosen = select_concepts(order)
    if not chosen:
        return []
    selected = content.save_placement_concepts(course_id, chosen)  # keeps an earlier choice
    for concept_id in content.concepts_missing_probe_questions(selected, QUESTIONS_PER_CONCEPT):
        content.set_concept_status(concept_id, "queued", None)
        jobs.enqueue_placement_probe(concept_id, PRIORITY_QUESTIONS)
    log.info("placement test of course %s: %s concepts", course_id, len(selected))
    return selected
