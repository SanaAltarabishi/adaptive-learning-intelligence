import asyncio
import json

from app.learning.study_plan import StudyPlanGenerator


class _LLM:
    def __init__(self, response):
        self.response = response
        self.request = None

    async def generate(self, system, user, json_mode=False, max_tokens=None):
        self.request = (system, json.loads(user), json_mode)
        return json.dumps(self.response)


def _plan(concept_id="concept-1"):
    return {
        "title": "Python basics",
        "overview": "Review core syntax before practice.",
        "milestones": [
            {
                "concept_id": concept_id,
                "objective": "Use strings accurately.",
                "activities": ["Review examples", "Complete a short quiz"],
                "estimated_minutes": 20,
            }
        ],
    }


def test_study_plan_generation_includes_progress_and_change_reason():
    llm = _LLM(_plan())
    generator = StudyPlanGenerator(llm)
    concepts = [{"id": "concept-1", "name": "Strings", "p_known": 0.4, "mastered": False}]

    plan = asyncio.run(
        generator.generate("Python", "en", concepts, "I need more examples", goal="Exam", daily_minutes=30)
    )

    assert plan["milestones"][0]["concept_id"] == "concept-1"
    assert llm.request[1]["learner_request"] == "I need more examples"
    assert llm.request[1]["goal"] == "Exam"
    assert llm.request[1]["daily_minutes"] == 30
    assert llm.request[1]["concepts"] == concepts
    assert llm.request[2] is True


def test_study_plan_falls_back_cleanly_on_invalid_llm_output():
    generator = StudyPlanGenerator(_LLM(_plan("other-concept")))

    plan = asyncio.run(
        generator.generate(
            "Python",
            "en",
            [{"id": "concept-1", "name": "Strings", "p_known": 0.2, "mastered": False}],
            None,
        )
    )

    assert len(plan["milestones"]) == 1
    assert plan["milestones"][0]["concept_id"] == "concept-1"
