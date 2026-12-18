"""Course pipeline phases, derived from one status row. Pure: no DB, no clock.

The UI shows these as a stepper, so the user always knows what is happening and what is next:
analyse files -> plan -> level-test questions -> (ready) -> first stage questions.
The server is the only authority: `ready` is set by ContentRepo.finalize_course_readiness, only
after every level-test question exists and was validated."""


def derive_phase(info: dict) -> dict:
    status = info.get("status") or "empty"
    concepts = int(info.get("concepts") or 0)
    ready = int(info.get("ready_concepts") or 0)
    generating = int(info.get("generating_concepts") or 0)
    failed = int(info.get("failed_concepts") or 0)
    job = info.get("job") or {}
    job_active = job.get("status") in ("queued", "running")

    if status == "empty":
        phase = "empty"
    elif status == "failed":
        phase = "failed"
    elif status == "processing" and (job_active or concepts == 0):
        phase = "analyzing" if concepts == 0 else "planning"
    elif status == "processing":
        phase = "preparing_level_test"  # roadmap done, level-test questions being generated
    elif generating > 0:
        phase = "generating_stages"
    else:
        phase = "ready"

    order = ["analyzing", "planning", "preparing_level_test", "generating_stages", "ready"]
    pos = order.index(phase) if phase in order else (0 if phase == "empty" else -1)
    steps = []
    for i, key in enumerate(order[:-1]):
        state = "done" if pos > i else ("active" if pos == i else "pending")
        if phase in ("failed", "empty"):
            state = "pending"
        steps.append({"key": key, "state": state})
    return {
        "phase": phase,
        "steps": steps,
        "placement_ready": status == "ready",
        "stages_ready": ready,
        "stages_generating": generating,
        "stages_failed": failed,
        "stages_total": concepts,
    }
