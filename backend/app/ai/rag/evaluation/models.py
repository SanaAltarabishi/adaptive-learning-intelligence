from typing import Literal

from pydantic import BaseModel, Field, model_validator


class GradedRelevance(BaseModel):
    chunk_id: str
    grade: int = Field(ge=0, le=3, strict=True)


class ExpectedFacet(BaseModel):
    id: str
    fact: str
    supported: bool
    evidence_chunk_ids: list[str]


class FacetPrediction(BaseModel):
    facet_id: str
    asserted: bool
    cited_chunk_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_citations(self):
        if len(set(self.cited_chunk_ids)) != len(self.cited_chunk_ids):
            raise ValueError("cited_chunk_ids must not contain duplicates")
        return self


class EvaluationCase(BaseModel):
    course_id: str
    question: str
    relevant_chunk_ids: list[str]
    case_id: str | None = None
    group_id: str | None = None
    answerability: Literal["answerable", "partial", "unanswerable"] | None = None
    query_form: Literal["direct", "paraphrased"] | None = None
    graded_relevance: list[GradedRelevance] | None = None
    expected_facets: list[ExpectedFacet] | None = None
    relevance_complete: bool | None = None

    @model_validator(mode="after")
    def validate_annotations(self):
        relevant_ids = set(self.relevant_chunk_ids)
        if len(relevant_ids) != len(self.relevant_chunk_ids):
            raise ValueError("relevant_chunk_ids must not contain duplicates")

        if self.graded_relevance is not None:
            grade_by_id = {item.chunk_id: item.grade for item in self.graded_relevance}
            if len(grade_by_id) != len(self.graded_relevance):
                raise ValueError("graded_relevance must not contain duplicate chunk_ids")
            positive_ids = {chunk_id for chunk_id, grade in grade_by_id.items() if grade > 0}
            if positive_ids != relevant_ids:
                raise ValueError(
                    "relevant_chunk_ids must match chunk_ids with positive graded relevance"
                )

        if self.expected_facets is not None:
            facet_ids = [facet.id for facet in self.expected_facets]
            if len(set(facet_ids)) != len(facet_ids):
                raise ValueError("expected_facets must not contain duplicate IDs")

            for facet in self.expected_facets:
                evidence_ids = set(facet.evidence_chunk_ids)
                if facet.supported and not evidence_ids:
                    raise ValueError("supported facets must include evidence chunk IDs")
                if not facet.supported and evidence_ids:
                    raise ValueError("unsupported facets must not include evidence chunk IDs")
                if not evidence_ids.issubset(relevant_ids):
                    raise ValueError("facet evidence must be listed in relevant_chunk_ids")

            support_flags = {facet.supported for facet in self.expected_facets}
            if self.answerability == "partial" and support_flags != {False, True}:
                raise ValueError(
                    "partial cases with expected_facets need supported and unsupported facets"
                )
            if self.answerability == "answerable" and False in support_flags:
                raise ValueError("answerable cases cannot contain unsupported expected facets")
            if self.answerability == "unanswerable" and True in support_flags:
                raise ValueError("unanswerable cases cannot contain supported expected facets")

        if self.answerability == "unanswerable" and relevant_ids:
            raise ValueError("unanswerable cases must not list relevant chunks")

        return self


