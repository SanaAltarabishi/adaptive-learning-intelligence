"""Question difficulty: calibration from real results and the in-session staircase."""

TIERS = (0.3, 0.5, 0.7)          # what the generator asks for
MIN_CALIBRATION_ATTEMPTS = 20
STEP = 0.2
LOW, HIGH = 0.1, 0.9
GAP_FOR_TOPUP = 0.2              # a gap this big between wanted and available -> generate more


def effective_difficulty(tier: float, attempts: int, correct: int,
                         min_attempts: int = MIN_CALIBRATION_ATTEMPTS) -> float:
    """The requested tier until enough students answered; then the measured one
    (share of wrong answers), blended so one odd cohort cannot flip a question."""
    if attempts < min_attempts:
        return tier
    measured = 1.0 - correct / attempts
    weight = min(1.0, attempts / (attempts + min_attempts))   # 0.5 at 20 attempts, rises
    return round(min(0.95, max(0.05, (1 - weight) * tier + weight * measured)), 3)


def staircase_target(start_p: float, outcomes: list[bool]) -> float:
    """Start at the student's level (start_p). Two correct answers in a row make the next
    question harder, one wrong answer makes it easier."""
    level = min(HIGH, max(LOW, start_p))
    streak = 0
    for ok in outcomes:
        if ok:
            streak += 1
            if streak >= 2:
                level, streak = min(HIGH, level + STEP), 0
        else:
            level, streak = max(LOW, level - STEP), 0
    return round(level, 3)
