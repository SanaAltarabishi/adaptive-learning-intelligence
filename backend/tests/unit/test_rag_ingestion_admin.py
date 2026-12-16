import asyncio
from io import BytesIO
from types import SimpleNamespace

import pytest
from starlette.datastructures import UploadFile

from app.api.v1 import courses as admin
from app.core.errors import NotFoundError


class _Pipeline:
    def __init__(self):
        self.call = None

    async def ingest_file_async(
        self, path, course_id, title=None, source_uri=None
    ):
        self.call = (path.name, course_id, title, source_uri)
        return SimpleNamespace(
            document_id="document-id",
            chunks=3,
            duplicate=False,
        )


class _ContentRepo:
    def __init__(self, exists=True):
        self.exists = exists
        self.status_changes = []

    def course_status(self, course_id):
        return {"id": course_id} if self.exists else None

    def set_course_status(self, course_id, status, summary):
        self.status_changes.append((course_id, status, summary))

    def count_processing(self, owner_id):
        return 0


class _Access:
    def __init__(self, owns=True):
        self.owns = owns

    def course(self, user_id, course_id):
        if not self.owns:
            raise NotFoundError("Course not found")
        return course_id


class _Store:
    def count_documents(self, course_id):
        return 0


class _JobsRepo:
    def __init__(self):
        self.enqueued = []

    def enqueue_unique(self, kind, payload):
        self.enqueued.append((kind, payload))
        return "job-id"


def _upload_file():
    return UploadFile(filename="original-name.pdf", file=BytesIO(b"pdf content"))


def test_upload_passes_original_filename_as_source_uri(monkeypatch):
    pipeline = _Pipeline()
    content = _ContentRepo()
    jobs = _JobsRepo()
    monkeypatch.setattr(
        admin, "get_settings", lambda: SimpleNamespace(max_upload_mb=1, max_documents_per_course=30,
                                  max_processing_courses_per_user=2)
    )

    response = asyncio.run(
        admin.upload_document(
            course_id="course-id",
            file=_upload_file(),
            user=SimpleNamespace(id="user-id"),
            access=_Access(),
            pipeline=pipeline,
            store=_Store(),
            content=content,
            jobs=jobs,
        )
    )

    assert pipeline.call == (
        "upload.pdf",
        "course-id",
        "original-name",
        "original-name.pdf",
    )
    assert response["document_id"] == "document-id"
    assert content.status_changes == [("course-id", "processing", None)]


def test_upload_rejects_unknown_course_before_ingestion(monkeypatch):
    pipeline = _Pipeline()
    content = _ContentRepo(exists=False)
    monkeypatch.setattr(
        admin, "get_settings", lambda: SimpleNamespace(max_upload_mb=1, max_documents_per_course=30,
                                  max_processing_courses_per_user=2)
    )

    with pytest.raises(NotFoundError, match="Course not found"):
        asyncio.run(
            admin.upload_document(
                course_id="missing",
                file=_upload_file(),
                user=SimpleNamespace(id="user-id"),
                access=_Access(owns=False),
                pipeline=pipeline,
                store=_Store(),
                content=content,
                jobs=_JobsRepo(),
            )
        )

    assert pipeline.call is None


