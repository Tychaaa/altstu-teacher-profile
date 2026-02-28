from __future__ import annotations

from typing import Optional

from models import PersonCandidate
from utils import confidence_label, normalize_fio, score_fio


def _hint_score(candidate: PersonCandidate, department: str = "", faculty: str = "") -> float:
    score = 0.0
    dep = normalize_fio(department)
    fac = normalize_fio(faculty)
    cand_dep = normalize_fio(candidate.department)

    if dep and dep in cand_dep:
        score += 0.12
    if fac and fac in cand_dep:
        score += 0.08
    if candidate.email:
        score += 0.05
    if candidate.phone:
        score += 0.03
    return min(score, 0.25)


def choose_best_candidate(
    query_fio: str,
    candidates: list[PersonCandidate],
    department: str = "",
    faculty: str = "",
) -> tuple[Optional[PersonCandidate], float, str]:
    best: Optional[PersonCandidate] = None
    best_score = 0.0

    for candidate in candidates:
        fio_score = score_fio(query_fio, candidate.fio)
        total = fio_score * 0.85 + _hint_score(candidate, department=department, faculty=faculty)
        if total > best_score:
            best_score = total
            best = candidate

    return best, best_score, confidence_label(best_score)
