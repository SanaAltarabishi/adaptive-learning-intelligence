from app.ai.content.processing_metrics import ProcessingMetrics


def test_emit_swallows_serialization_and_logging_failures(monkeypatch):
    metrics = ProcessingMetrics("job-id", "course-id", "test-model")
    logger_calls = []

    def failing_log(*args, **kwargs):
        logger_calls.append(args)
        raise RuntimeError("logging failure")

    monkeypatch.setattr("app.ai.content.processing_metrics.log.info", failing_log)

    metrics.emit("TEST", "not_serializable", value=object())
    metrics.emit("TEST", "logger_failure")

    assert len(logger_calls) == 1


