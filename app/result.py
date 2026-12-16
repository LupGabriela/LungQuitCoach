"""Build the structured result from a questionnaire (and optional X-ray info).
The structured result is the ONLY source of facts for the explanation step."""
from __future__ import annotations

from .risk.plcom2012 import HORIZON_YEARS, PlcoInputs, as_in_100, in_validated_age_range, risk_6y
from .risk.scenarios import YEARS, run_scenarios
from .schemas import NOT_NAMED, Questionnaire, XrayInfo

SCHEMA_VERSION = "1.2"  # 1.2: xray.doctor_check; Mass, Nodule, Lung Lesion never named
LATER_YEAR = 5  # the explanation texts use the scenario values of this year


def to_plco_inputs(q: Questionnaire) -> PlcoInputs:
    return PlcoInputs(
        age=q.age, race=q.race, education=q.education, bmi=q.bmi, copd=q.copd,
        personal_cancer_history=q.personal_cancer_history,
        family_history_lung_cancer=q.family_history_lung_cancer,
        current_smoker=q.smoking_status == "current",
        cigs_per_day=q.cigs_per_day, smoking_years=q.smoking_years,
        quit_years=0.0 if q.smoking_status == "current" else q.quit_years,
    )


def _direction(a: float, b: float, tol: float = 1e-4) -> str:
    if b < a - tol:
        return "lower"
    if b > a + tol:
        return "higher"
    return "similar"


def describe_person(q: Questionnaire) -> dict:
    """Background for a personal text, in coarse groups instead of numbers, because the LLM
    must not write numbers. The group limits are design choices. A past cancer is left out
    on purpose: a small model should not write about it."""
    return {
        "smoked": "very_long" if q.smoking_years >= 20 else "some_years",
        "amount": ("few" if q.cigs_per_day <= 10 else "under_pack" if q.cigs_per_day < 18
                   else "pack" if q.cigs_per_day <= 22 else "over_pack"),
        "stopped": (None if q.smoking_status == "current" else "recently" if q.quit_years < 2
                    else "some_years" if q.quit_years < 10 else "long_ago"),
        "copd": q.copd, "family_history": q.family_history_lung_cancer}


def build_result(q: Questionnaire, xray: XrayInfo | None = None) -> dict:
    x = to_plco_inputs(q)
    p = risk_6y(x)
    sc = run_scenarios(x)
    scenarios: dict = {}
    for name, block in sc["scenarios"].items():
        scenarios[name] = {"label": block["label"]}
        for pt in block["points"]:
            scenarios[name][f"y{pt['year']}"] = {
                "risk_6y": pt["risk_6y"],
                "display": as_in_100(pt["risk_6y"], q.language),
                "outside_validated_age": pt["outside_validated_age"],
            }
    # Directions are computed in code, never by the LLM. A choice (quit / increase)
    # is compared with "continue" at the same future year; "continue" itself is
    # compared with today. Comparing "quit now" with today would mix the effect
    # of quitting with the effect of getting older.
    last = f"y{YEARS[-1]}"
    directions = {}
    cont = scenarios.get("continue", {}).get(last)
    if cont:
        directions["continue"] = _direction(p, cont["risk_6y"])
        for name in ("quit_now", "increase"):
            if name in scenarios and last in scenarios[name]:
                directions[name] = _direction(cont["risk_6y"], scenarios[name][last]["risk_6y"])
    return {
        "schema_version": SCHEMA_VERSION,
        "language": q.language,
        "smoking_status": q.smoking_status,
        "person": describe_person(q),
        "plco": {
            "risk_6y": p,
            "display": as_in_100(p, q.language),
            "horizon_years": HORIZON_YEARS,
            "horizon_display": f"{HORIZON_YEARS} years" if q.language == "en" else f"{HORIZON_YEARS} ani",
            "outside_validated_age": not in_validated_age_range(q.age),
        },
        "scenarios": scenarios,
        "direction": directions,
        "xray": _xray_for_text(xray or XrayInfo()),
    }


def _xray_for_text(xray: XrayInfo) -> dict:
    """Drop the labels that are never named (schemas.NOT_NAMED); a flagged one becomes
    "a doctor should look at the image"."""
    xr = xray.model_dump()
    xr["doctor_check"] = bool(xr["doctor_check"] or xr["flagged"])
    xr["flagged"] = [k for k in xr["flagged"] if k not in NOT_NAMED]
    xr["not_flagged"] = [k for k in xr["not_flagged"] if k not in NOT_NAMED]
    return xr


def allowed_markers(result: dict) -> dict[str, str]:
    """Map every marker the LLM may use to the text the program fills in."""
    m = {"plco.display": result["plco"]["display"],
         "plco.horizon": result["plco"]["horizon_display"],
         # adjective form, e.g. "6-year chance": a future scenario value is still a
         # 6-year risk, only calculated again later
         "plco.horizon_adj": (f"{result['plco']['horizon_years']}-year" if result["language"] == "en"
                              else f"pe {result['plco']['horizon_years']} ani")}
    for name, block in result["scenarios"].items():
        for key, val in block.items():
            if key.startswith("y"):
                m[f"scen.{name}.{key}"] = val["display"]
                yr = key[1:]
                m[f"scen.{name}.{key}.when"] = (f"in {yr} years" if result["language"] == "en"
                                                 else f"peste {yr} ani")
    if any(f"y{LATER_YEAR}" in block for block in result["scenarios"].values()):
        # without "in" / "peste", because LLMs always write that word themselves
        m["later"] = f"{LATER_YEAR} years" if result["language"] == "en" else f"{LATER_YEAR} ani"
    xr = result["xray"]
    if xr["provided"] and xr["flagged"]:
        m["xray.flagged_list"] = ", ".join(xr["flagged"]).replace("_", " ")
    return m
