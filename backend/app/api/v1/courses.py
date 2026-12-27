"""courses (merged module)."""

import tempfile
from app.ai.rag.ingestion import IngestionPipeline
from app.ai.rag.retrieval import ChunkStore
from app.api.deps import (
    get_access,
    get_content_repo,
    get_jobs_repo,
    get_pipeline,
    get_repo,
    get_store,
)
from app.core.access import Access
from app.core.config import Settings, get_settings
from app.core.course_phase import derive_phase
from app.core.errors import ConflictError, IngestionError
from app.core.security import CurrentUser, current_user
from app.repositories.content_repo import ContentRepo
from app.repositories.jobs_repo import JobsRepo
from app.repositories.learning_repo import LearningRepo
from app.schemas import CourseOut, DocumentOut, ReportIn, ReportOut
from bs4 import BeautifulSoup
from fastapi import APIRouter, Depends, File, Form, UploadFile
from pathlib import Path
from pydantic import BaseModel, Field

# ==================== courses ====================
_MAIN_SELECTORS = ("[role=main]", "main", "article", "div.body", "#content")
_NOISE = (
    "script, style, noscript, nav, footer, header, aside, form, svg, "
    ".sphinxsidebar, .related, .headerlink, .toctree-wrapper, .footer"
)


def clean_html(data: bytes) -> bytes:
    """Keep only the main article of an HTML page; drop navigation, sidebars, footers."""
    soup = BeautifulSoup(data, "html.parser")
    root = next(
        (n for s in _MAIN_SELECTORS if (n := soup.select_one(s))), soup.body or soup
    )
    for tag in root.select(_NOISE):
        tag.decompose()
    #  title = escape(soup.title.get_text(strip=True)) if soup.title else ""
    return (
        f"<!DOCTYPE html><html><head><meta charset='utf-8'></head>"
        f"<body>{root}</body></html>"
    ).encode("utf-8")


courses_router = APIRouter(tags=["courses"])
ALLOWED = {
    ".pdf",
    ".docx",
    ".pptx",
    ".html",
    ".htm",
    ".md",
    ".txt",
    ".png",
    ".jpg",
    ".jpeg",
}


class CourseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    language: str = Field(default="en", max_length=10)


def _guard_processing_quota(content: ContentRepo, user_id: str, course_id: str) -> None:
    """One user cannot fill the (single, local) LLM queue with unlimited courses."""
    info = content.course_status(course_id) or {}
    if info.get("status") == "processing":
        return  # joining the run that is already going
    limit = get_settings().max_processing_courses_per_user
    if content.count_processing(user_id) >= limit:
        raise ConflictError(
            f"You already have {limit} courses being processed. Wait until one is ready."
        )


@courses_router.get("/courses", response_model=list[CourseOut])
def list_courses(
    user: CurrentUser = Depends(current_user), repo: LearningRepo = Depends(get_repo)
) -> list[CourseOut]:
    """Only the caller's own courses."""
    return [CourseOut(**c) for c in repo.list_courses(user.id)]


@courses_router.post("/courses", response_model=CourseOut, status_code=201)
def create_course(
    body: CourseIn,
    user: CurrentUser = Depends(current_user),
    repo: LearningRepo = Depends(get_repo),
) -> CourseOut:
    if repo.count_courses(user.id) >= get_settings().max_courses_per_user:
        raise ConflictError(
            f"You reached the limit of {get_settings().max_courses_per_user} courses. "
            "Delete one to create another."
        )
    course_id = repo.create_course(user.id, body.title.strip(), body.language)
    return CourseOut(
        id=course_id,
        title=body.title.strip(),
        language=body.language,
        status="empty",
        documents=0,
    )


@courses_router.delete("/courses/{course_id}")
def delete_course(
    course_id: str,
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    repo: LearningRepo = Depends(get_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    access.course(user.id, course_id)
    jobs.cancel_course_jobs(course_id)
    repo.delete_course(course_id)
    return {"deleted": course_id}


@courses_router.get("/courses/{course_id}/status")
def course_status(
    course_id: str,
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    content: ContentRepo = Depends(get_content_repo),
) -> dict:
    access.course(user.id, course_id)
    info = content.course_status(course_id)  # one query: status, counts, job
    if not info:
        return {"job": None}
    return {**info, **derive_phase(info)}


@courses_router.get("/courses/{course_id}/documents", response_model=list[DocumentOut])
def list_documents(
    course_id: str,
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    store: ChunkStore = Depends(get_store),
) -> list[DocumentOut]:
    access.course(user.id, course_id)
    return [DocumentOut(**d) for d in store.list_documents(course_id)]

#___________________________________________
@courses_router.post("/courses/{course_id}/documents")
async def upload_document(
    course_id: str,
    process: bool = Form(
        True
    ),  # when user tap on reprocess button,it start from zero for the concepts, questions, progress and build new roadmap
    file: UploadFile = File(...),
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    pipeline: IngestionPipeline = Depends(get_pipeline),
    store: ChunkStore = Depends(get_store),
    content: ContentRepo = Depends(get_content_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    """Upload source material into one of YOUR courses. Concepts, path and questions are
    automatic. process=false stores and indexes the file without starting processing, so many
    files can be uploaded first and processed once via POST /courses/{id}/process."""
    access.course(user.id, course_id)  # check if this couse is for the user
    settings = get_settings()
    if store.count_documents(course_id) >= settings.max_documents_per_course:
        raise ConflictError(
            f"A course can hold up to {settings.max_documents_per_course} files."
        )
    filename = Path(file.filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED:
        raise IngestionError(f"Unsupported file type: {suffix or 'unknown'}")
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise IngestionError("File too large")
    if suffix in {".html", ".htm"}:
        data = clean_html(
            data
        )  # similar to the clean_html function in the HTML parser put this in HTTP level
    if process:
        _guard_processing_quota(content, user.id, course_id)
    with tempfile.TemporaryDirectory() as tmp:  # as we see in the digram
        path = Path(tmp) / f"upload{suffix}"
        path.write_bytes(data)
        res = await pipeline.ingest_file_async(
            path, course_id, Path(filename).stem, source_uri=filename
        )
    job_id = None
    if not res.duplicate and process:
        content.set_course_status(course_id, "processing", None)
        job_id = jobs.enqueue_unique("process_course", {"course_id": course_id})
    return {
        "document_id": res.document_id,
        "chunks": res.chunks,
        "duplicate": res.duplicate,
        "job_id": job_id,
    }

#___________________________________________
@courses_router.delete("/courses/{course_id}/documents/{document_id}")
def delete_document(
    course_id: str,
    document_id: str,
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    store: ChunkStore = Depends(get_store),
) -> dict:
    access.course(user.id, course_id)
    if access.document(user.id, document_id) != course_id:
        from app.core.errors import NotFoundError

        raise NotFoundError("Document not found")
    store.delete_document(document_id)
    return {"deleted": document_id}


@courses_router.post("/courses/{course_id}/process")
def start_processing(
    course_id: str,
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    content: ContentRepo = Depends(get_content_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    """Start (or join) one processing run after all documents were uploaded."""
    access.course(user.id, course_id)
    _guard_processing_quota(content, user.id, course_id)
    content.set_course_status(course_id, "processing", None)
    return {"job_id": jobs.enqueue_unique("process_course", {"course_id": course_id})}


@courses_router.post("/courses/{course_id}/reprocess")
def reprocess(
    course_id: str,
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    content: ContentRepo = Depends(get_content_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    access.course(user.id, course_id)
    _guard_processing_quota(content, user.id, course_id)
    content.set_course_status(course_id, "processing", None)
    # force: rebuild the roadmap from scratch (drops old concepts, questions and progress)
    return {
        "job_id": jobs.enqueue_unique(
            "process_course", {"course_id": course_id, "force": True}
        )
    }


# ==================== reports ====================
reports_router = APIRouter(tags=["reports"])


@reports_router.post("/questions/{question_id}/report", response_model=ReportOut)
def report(
    question_id: str,
    body: ReportIn,
    user: CurrentUser = Depends(current_user),
    repo: ContentRepo = Depends(get_content_repo),
    access: Access = Depends(get_access),
    s: Settings = Depends(get_settings),
) -> ReportOut:
    access.question(user.id, question_id)
    _, quarantined = repo.add_report(
        question_id, user.id, body.reason, body.note, s.report_quarantine_threshold
    )
    return ReportOut(reported=True, quarantined=quarantined)


routers = (
    courses_router,
    reports_router,
)
