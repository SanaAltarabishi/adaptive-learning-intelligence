from dataclasses import dataclass


@dataclass(frozen=True)
class BKTParams:
    p_init: float = 0.2
    p_learn: float = 0.15
    p_slip: float = 0.1
    p_guess: float = 0.2

    def __post_init__(self) -> None:
        for name in ("p_init", "p_learn", "p_slip", "p_guess"):
            v = getattr(self, name)
            if not 0.0 <= v <= 1.0:
                raise ValueError(f"{name} must be in [0, 1], got {v}")
        if self.p_slip + self.p_guess >= 1.0:
            raise ValueError("p_slip + p_guess must be < 1 (model degeneracy)")


def update_mastery(p_known: float, correct: bool, params: BKTParams) -> float:
    """Standard BKT: Bayesian posterior given the observation, then learning transition."""
    if correct:
        num = p_known * (1 - params.p_slip)
        den = num + (1 - p_known) * params.p_guess
    else:
        num = p_known * params.p_slip
        den = num + (1 - p_known) * (1 - params.p_guess)
    posterior = num / den if den > 0 else p_known
    return posterior + (1 - posterior) * params.p_learn


def is_mastered(p_known: float, threshold: float = 0.95) -> bool:
    return p_known >= threshold
