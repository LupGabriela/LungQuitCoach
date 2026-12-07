"""Illustration stage for the 3D lung (thesis plan, section 8.5.2).

The 3D lung is an ILLUSTRATION, not a prediction. No validated model predicts what
a person's lungs will look like, so this module only decides WHICH artistic stage
the viewer shows. Stage s is a number between 0 and 3:

    0 = healthy, 1 = mild, 2 = moderate, 3 = severe   (artistic shapes, not CT findings)

Starting stage s0 (today):
* with a lung-function test (post-bronchodilator FEV1/FVC < 0.7): GOLD 1 -> 1,
  GOLD 2 -> 2, GOLD 3 or 4 -> 3 (GOLD grades: FEV1 >= 80 %, 50-79 %, 30-49 %, < 30 %
  of predicted; GOLD 2026 Pocket Guide);
* questionnaire only: COPD reported, or >= 20 pack-years -> 1, otherwise 0
  (20 pack-years = USPSTF 2021 "heavy smoking" criterion, used only as a marker).
  Without a lung-function test the picture never starts above "mild".

Pace: s(t) = min(3, s0 + t / T) with T = 5 years for "continue" and "increase"
and T = 10 years for "quit now" and for former smokers. The 5-year step and the
equal pace for "increase" are DESIGN CHOICES. The factor 2 between continuing and
quitting follows the FEV1 decline of 62 vs 31 mL/year in continuing smokers vs
sustained quitters in the Lung Health Study (Scanlon et al., AJRCCM 2000).

The patient's X-ray and risk number are NOT used here.
"""
from __future__ import annotations

from ..schemas import Questionnaire, Spirometry

MAX_STAGE = 3.0
PACE_YEARS = {"continue": 5.0, "increase": 5.0, "quit_now": 10.0}
FORMER_SMOKER_PACE_YEARS = 10.0
PACK_YEARS_MARKER = 20.0
YEARS = (0, 3, 5, 7)

# morph targets in the GLB, in order. Each target is an INCREMENT on the previous one,
# so weight_i = clamp(s - i, 0, 1) blends smoothly from healthy to severe.
MORPH_TARGETS = ("stage_mild", "stage_moderate", "stage_severe")

STAGE_NAMES = {
    "en": ("healthy", "mild", "moderate", "severe"),
    "ro": ("sănătos", "ușor", "moderat", "sever"),
}
WATERMARK = {"en": "ILLUSTRATION - NOT A PREDICTION", "ro": "ILUSTRAȚIE - NU ESTE O PREDICȚIE"}
LEGEND = {
    "en": ("How your lungs could look under this choice, starting from your smoking history. "
           "An artistic illustration, not a picture of your own lungs."),
    "ro": ("Cum ar putea arăta plămânii tăi cu această alegere, pornind de la istoricul de fumat. "
           "O ilustrație artistică, nu o imagine a plămânilor tăi."),
}
SCENARIO_LABELS = {
    "en": {"quit_now": "If you stop smoking now", "continue": "If you keep smoking as now",
           "increase": "If you smoke more (least reliable)"},
    "ro": {"quit_now": "Dacă renunți acum la fumat", "continue": "Dacă fumezi la fel ca acum",
           "increase": "Dacă fumezi mai mult (cea mai nesigură variantă)"},
}


FORMER_LABEL = {"en": "If you stay smoke-free", "ro": "Dacă rămâi nefumător"}
BASIS_TEXT = {
    "en": {"questionnaire": "smoking history (no sign of lung damage reported)",
           "questionnaire_copd_or_20_pack_years": "smoking history (COPD or at least 20 pack-years)",
           "spirometry_no_obstruction": "lung-function test (no airflow obstruction)",
           "spirometry_gold": "lung-function test (GOLD grade {g})"},
    "ro": {"questionnaire": "istoricul de fumat (nicio afectare raportată)",
           "questionnaire_copd_or_20_pack_years": "istoricul de fumat (BPOC sau cel puțin 20 de pachete-an)",
           "spirometry_no_obstruction": "testul funcțional pulmonar (fără obstrucție)",
           "spirometry_gold": "testul funcțional pulmonar (stadiul GOLD {g})"},
}


def basis_text(basis: str, lang: str) -> str:
    if basis.startswith("spirometry_gold_"):
        return BASIS_TEXT[lang]["spirometry_gold"].format(g=basis.rsplit("_", 1)[1])
    return BASIS_TEXT[lang][basis]


def pack_years(q: Questionnaire) -> float:
    return q.cigs_per_day / 20.0 * q.smoking_years


def gold_grade(sp: Spirometry) -> int | None:
    """GOLD grade 1-4, or None when FEV1/FVC >= 0.7 (no airflow obstruction)."""
    if sp.fev1_fvc >= 0.7:
        return None
    p = sp.fev1_pct_predicted
    if p >= 80:
        return 1
    if p >= 50:
        return 2
    if p >= 30:
        return 3
    return 4


def start_stage(q: Questionnaire) -> tuple[float, str]:
    """Return (s0, basis). basis says which rule was used, for the UI and the thesis."""
    if q.spirometry is not None:
        g = gold_grade(q.spirometry)
        if g is None:
            return 0.0, "spirometry_no_obstruction"
        return float(min(g, 3)), f"spirometry_gold_{g}"
    if q.copd or pack_years(q) >= PACK_YEARS_MARKER:
        return 1.0, "questionnaire_copd_or_20_pack_years"
    return 0.0, "questionnaire"


def pace_years(q: Questionnaire, scenario: str) -> float | None:
    """Years per stage, or None if the scenario does not apply."""
    if scenario not in PACE_YEARS:
        raise ValueError(f"unknown scenario: {scenario}")
    if q.smoking_status == "former":
        if scenario == "increase":
            return None
        return FORMER_SMOKER_PACE_YEARS
    return PACE_YEARS[scenario]


def stage_at(s0: float, t: float, pace: float) -> float:
    if t < 0:
        raise ValueError("t must be >= 0")
    return min(MAX_STAGE, s0 + t / pace)


def morph_weights(s: float) -> dict[str, float]:
    return {name: round(min(max(s - i, 0.0), 1.0), 4) for i, name in enumerate(MORPH_TARGETS)}


def stage_name(s: float, lang: str) -> str:
    return STAGE_NAMES[lang][min(int(s + 1e-9), 3)]


def build_visual(q: Questionnaire, years: tuple[int, ...] = YEARS) -> dict:
    """Everything the 3D viewer needs. Facts for the viewer come only from here."""
    lang = q.language
    s0, basis = start_stage(q)
    scenarios = {}
    former = q.smoking_status == "former"
    for name in PACE_YEARS:
        pace = pace_years(q, name)
        # a former smoker has one path in the scenario engine ("quit_now" and "continue"
        # are the same there), so the viewer shows it once, as "stay smoke-free"
        if pace is None or (former and name == "continue"):
            continue
        pts = []
        for t in years:
            s = stage_at(s0, t, pace)
            pts.append({"year": t, "stage": round(s, 4), "stage_name": stage_name(s, lang),
                        "morph": morph_weights(s)})
        label = FORMER_LABEL[lang] if former else SCENARIO_LABELS[lang][name]
        scenarios[name] = {"label": label, "years_per_stage": pace,
                           "points": pts}
    return {
        "kind": "illustration",
        "language": lang,
        "start_stage": s0,
        "start_basis": basis,
        "start_basis_text": basis_text(basis, lang),
        "pack_years": round(pack_years(q), 1),
        "max_stage": MAX_STAGE,
        "morph_targets": list(MORPH_TARGETS),
        "scenarios": scenarios,
        "watermark": WATERMARK[lang],
        "legend": LEGEND[lang],
        "design_choices": ["5 years per stage when smoking (continue, increase)",
                           "same pace for 'increase' as for 'continue' (no source for faster)",
                           "shapes are artistic, not CT findings"],
    }
