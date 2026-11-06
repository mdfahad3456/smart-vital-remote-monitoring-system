"""Patient risk category (Low / Medium / High) from chronic conditions and synthetic history.

risk_score = sum(condition weights) + multimorbidity bonus + age points + admission points
  * condition weights: hypertension 1, type 2 diabetes 1, type 1 diabetes 2, cardiac arrhythmia 2
  * +1 if the patient has two or more chronic conditions
  * age: <50 -> 0, 50-69 -> 1, >=70 -> 2
  * hospital admissions in the last 12 months: 0 -> 0, 1 -> 1, >=2 -> 2
category: 0-2 LOW, 3-4 MEDIUM, >=5 HIGH

This is a documented project ASSUMPTION, loosely in the spirit of comorbidity indices; it is not
a clinically validated risk tool.
"""
from __future__ import annotations

CONDITIONS: dict[str, dict] = {
    "HTN": {"name": "Hypertension", "risk_weight": 1},
    "T2DM": {"name": "Type 2 diabetes mellitus", "risk_weight": 1},
    "T1DM": {"name": "Type 1 diabetes mellitus", "risk_weight": 2},
    "AF": {"name": "Cardiac arrhythmia (atrial fibrillation)", "risk_weight": 2},
}
DIABETES_CODES = {"T1DM", "T2DM"}


def risk_score(condition_codes: list[str] | set[str], age: int, prior_admissions_12m: int) -> int:
    codes = set(condition_codes)
    unknown = codes - CONDITIONS.keys()
    if unknown:
        raise ValueError(f"Unknown condition codes: {sorted(unknown)}")
    score = sum(CONDITIONS[c]["risk_weight"] for c in codes)
    if len(codes) >= 2:
        score += 1
    score += 0 if age < 50 else (1 if age < 70 else 2)
    score += min(max(int(prior_admissions_12m), 0), 2)
    return score


def risk_category(score: int) -> str:
    if score <= 2:
        return "LOW"
    if score <= 4:
        return "MEDIUM"
    return "HIGH"


def assess(condition_codes, age: int, prior_admissions_12m: int) -> tuple[int, str]:
    s = risk_score(condition_codes, age, prior_admissions_12m)
    return s, risk_category(s)


def context_features(condition_codes, age: int, score: int) -> dict[str, float]:
    codes = set(condition_codes)
    return {
        "age": float(age),
        "n_conditions": float(len(codes)),
        "has_htn": float("HTN" in codes),
        "has_diabetes": float(bool(codes & DIABETES_CODES)),
        "has_af": float("AF" in codes),
        "risk_score": float(score),
        "glucose_monitored": float(bool(codes & DIABETES_CODES)),
    }
