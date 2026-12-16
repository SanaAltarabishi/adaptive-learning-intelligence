class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_failed"


class UnauthorizedError(AppError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class StageLockedError(AppError):
    status_code = 403
    code = "stage_locked"


class LLMUnavailableError(AppError):
    status_code = 503
    code = "llm_unavailable"


class IngestionError(AppError):
    status_code = 422
    code = "ingestion_failed"


