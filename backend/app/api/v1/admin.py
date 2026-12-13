import tempfile
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field
from app.ai.rag.ingestion.pipeline import IngestionPipeline
from app.api.deps import (
    get_content_repo,
    get_jobs_repo,
    get_pipeline,
    get_repo,
    get_store,
)
from app.core.config import get_settings
from app.core.errors import IngestionError, NotFoundError
from app.core.security import CurrentUser, require_admin
from app.repositories.content_repo import ContentRepo
from app.repositories.jobs_repo import JobsRepo
from app.repositories.learning_repo import LearningRepo
#from html import escape
from bs4 import BeautifulSoup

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


router = APIRouter(prefix="/admin", tags=["admin"])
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
    language: str = "en"


class QuestionStatusIn(BaseModel):
    status: str = Field(pattern="^(active|quarantined|rejected)$")


@router.post("/courses")
def create_course(
    body: CourseIn,
    _: CurrentUser = Depends(require_admin),
    repo: LearningRepo = Depends(get_repo),
) -> dict:
    return {"id": repo.create_course(body.title, body.language)}


@router.post("/documents")
async def upload_document(
    course_id: str = Form(...),
    process: bool = Form(True),
    file: UploadFile = File(...),
    _: CurrentUser = Depends(require_admin),
    pipeline: IngestionPipeline = Depends(get_pipeline),
    content: ContentRepo = Depends(get_content_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    """The only manual input: the source material. Concepts, path and questions are automatic.

    process=false stores and indexes the file without starting course processing, so many
    files can be uploaded first and processed once via POST /courses/{id}/process.
    """
    if not content.course_status(course_id):
        raise NotFoundError("Course not found")
    filename = Path(file.filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED:
        raise IngestionError(f"Unsupported file type: {suffix or 'unknown'}")
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise IngestionError("File too large")
    if suffix in {".html", ".htm"}:
        data = clean_html(data)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"upload{suffix}"
        path.write_bytes(data)
        res = await pipeline.ingest_file_async(
            path,
            course_id,
            Path(filename).stem,
            source_uri=filename,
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


@router.post("/courses/{course_id}/process")
def start_processing(
    course_id: str,
    _: CurrentUser = Depends(require_admin),
    content: ContentRepo = Depends(get_content_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    """Start (or join) one processing run after all documents were uploaded."""
    if not content.course_status(course_id):
        raise NotFoundError("Course not found")
    content.set_course_status(course_id, "processing", None)
    return {"job_id": jobs.enqueue_unique("process_course", {"course_id": course_id})}


@router.post("/courses/{course_id}/reprocess")
def reprocess(
    course_id: str,
    _: CurrentUser = Depends(require_admin),
    content: ContentRepo = Depends(get_content_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    if not content.course_status(course_id):
        raise NotFoundError("Course not found")
    content.set_course_status(course_id, "processing", None)
    # force: rebuild the roadmap from scratch (drops old concepts, questions and progress)
    return {
        "job_id": jobs.enqueue_unique(
            "process_course", {"course_id": course_id, "force": True}
        )
    }


@router.get("/courses/{course_id}/status")
def course_status(
    course_id: str,
    _: CurrentUser = Depends(require_admin),
    content: ContentRepo = Depends(get_content_repo),
    jobs: JobsRepo = Depends(get_jobs_repo),
) -> dict:
    info = content.course_status(course_id)
    if not info:
        raise NotFoundError("Course not found")
    return {**info, "job": jobs.latest_for_course(course_id)}


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: str, _: CurrentUser = Depends(require_admin), store=Depends(get_store)
) -> dict:
    store.delete_document(document_id)
    return {"deleted": document_id}


@router.post("/questions/{question_id}/status")
def set_question_status(
    question_id: str,
    body: QuestionStatusIn,
    _: CurrentUser = Depends(require_admin),
    content: ContentRepo = Depends(get_content_repo),
) -> dict:
    """Optional manual override only (e.g. restore a quarantined question)."""
    if not content.set_question_status(question_id, body.status):
        raise NotFoundError("Question not found")
    return {"id": question_id, "status": body.status}
