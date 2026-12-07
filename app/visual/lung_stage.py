"""Illustration stage for the 3D lung (thesis plan, section 8.5.2), version 2.

The 3D lung is an ILLUSTRATION, not a prediction. No validated model predicts what a
person's lungs will look like. Version 2 ties every number the viewer uses to a
published source, so the picture is "evidence-anchored" instead of artistic only.

1. Scale: the Fleischner grade of centrilobular emphysema on CT
   g in [0, 5]: 0 absent, 1 trace, 2 mild, 3 moderate, 4 confluent, 5 advanced destructive.
   Grades: Lynch et al., "CT-Definable Subtypes of COPD: A Statement of the Fleischner
   Society", Radiology 2015;277:192-205. Integer scores 0-5 as in Oh et al., Radiology
   2022;304:672-679. Mild = scattered lucencies, about 0.5 % of the upper lung zone;
   moderate = more than 5 % of the upper zone; confluent = lucencies merge, no extensive
   hyperexpansion; advanced destructive = lobular hyperexpansion, distorted architecture.
   Smoking-related centrilobular emphysema is usually worse in the upper zones.

2. Starting grade g0 = the MEDIAN grade of COPDGene smokers in the same group.
   Counts: El Kaddouri et al., Radiology 2021;298:441-449, Table 2 (4166 current and
   former smokers, >= 10 pack-years, visual Fleischner scores). The medians are COMPUTED
   from the counts below, so the rule can be checked and re-run.
   * lung-function test given: group = GOLD 0, PRISm or GOLD 1-4;
   * questionnaire only, COPD reported: group = GOLD 1-4 together;
   * questionnaire only, >= 10 pack-years: group = all 4166 smokers (spirometry unknown,
     and many smokers have undiagnosed COPD);
   * questionnaire only, < 10 pack-years: below the studied range -> 0 (absent), flagged.
   GOLD and visual emphysema agree only loosely: 44 % of GOLD 0 smokers in this table
   have trace or worse emphysema. The full distribution is returned with the picture.

3. Pace: average grades gained per year.
   Oh et al. 2022 (COPDGene, 5056 smokers): 26 % rose by at least one Fleischner grade
   in 5 years, mostly by one grade. We read this as 0.26 grades per 5 years for the
   whole cohort (a slight underestimate, since a few rose by two grades). Continuing
   smokers are given twice the rate of quitters, following the FEV1 decline of 62 vs
   31 mL/year in the Lung Health Study (Scanlon et al., AJRCCM 2000). With 49 % current
   smokers in COPDGene (Radiology 2023;307:e222786) this gives the rates below.
   The grade never goes down: lost lung tissue does not come back (Fletcher & Peto,
   BMJ 1977).

4. Mapping to the current 3D model: visual stage s = g * 3/5 drives the three morph
   targets (stage_mild, stage_moderate, stage_severe). The morph SHAPES are still the
   version-1 artistic shapes; matching them to the grade features is the next step.

The patient's X-ray and risk number are NOT used here.
"""
from __future__ import annotations

from ..schemas import Questionnaire, Spirometry

# ----------------------------------------------------------------------------- evidence
GRADES = ("absent", "trace", "mild", "moderate", "confluent", "advanced_destructive")
MAX_GRADE = 5.0

# El Kaddouri et al., Radiology 2021, Table 2: participants per GOLD group (rows) and
# visual grade (columns: absent, trace, mild, moderate, confluent, advanced destructive).
COPDGENE_COUNTS = {
    "PRISm": (247, 132, 80, 31, 5, 0),
    "GOLD0": (1126, 408, 347, 119, 15, 1),
    "GOLD1": (90, 71, 98, 86, 34, 6),
    "GOLD2": (148, 115, 207, 187, 108, 33),
    "GOLD3": (26, 44, 70, 109, 102, 35),
    "GOLD4": (4, 1, 10, 15, 26, 30),
}
COPDGENE_MIN_PACK_YEARS = 10.0
COPDGENE_AGE_RANGE = (45, 80)

# Oh et al., Radiology 2022: share of smokers whose grade rose in 5 years.
COHORT_GRADE_GAIN_5Y = 0.26
CURRENT_SMOKER_SHARE = 0.49   # COPDGene 10-year study, Radiology 2023
SMOKING_RATE_FACTOR = 2.0     # Lung Health Study: 62 vs 31 mL/year FEV1 decline

_former = COHORT_GRADE_GAIN_5Y / (CURRENT_SMOKER_SHARE * SMOKING_RATE_FACTOR
                                  + (1 - CURRENT_SMOKER_SHARE)) / 5.0
GRADE_RATE = {                 # grades per year
    "continue": SMOKING_RATE_FACTOR * _former,
    "increase": SMOKING_RATE_FACTOR * _former,   # DESIGN CHOICE: no source for faster
    "quit_now": _former,
}
FORMER_SMOKER_RATE = _former

# ----------------------------------------------------------------------------- viewer
MAX_STAGE = 3.0
YEARS = (0, 3, 5, 7)
MORPH_TARGETS = ("stage_mild", "stage_moderate", "stage_severe")

GRADE_NAMES = {   # plain words for users; the Fleischner name is returned separately
    "en": ("no visible damage", "very slight", "slight", "moderate", "large merged areas",
           "advanced"),
    "ro": ("fără afectare vizibilă", "foarte ușoară", "ușoară", "moderată", "zone mari unite",
           "avansată"),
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
    "en": {"questionnaire_low_exposure": "smoking history (under 10 pack-years, below the studied range)",
           "questionnaire": "smoking history (typical for smokers with 10 or more pack-years)",
           "questionnaire_copd": "smoking history and reported COPD",
           "spirometry_no_obstruction": "lung-function test (no airflow obstruction)",
           "spirometry_prism": "lung-function test (low FEV1 without obstruction)",
           "spirometry_gold": "lung-function test (GOLD grade {g})"},
    "ro": {"questionnaire_low_exposure": "istoricul de fumat (sub 10 pachete-an, sub intervalul studiat)",
           "questionnaire": "istoricul de fumat (tipic pentru fumătorii cu cel puțin 10 pachete-an)",
           "questionnaire_copd": "istoricul de fumat și BPOC raportată",
           "spirometry_no_obstruction": "testul funcțional pulmonar (fără obstrucție)",
           "spirometry_prism": "testul funcțional pulmonar (FEV1 scăzut fără obstrucție)",
           "spirometry_gold": "testul funcțional pulmonar (stadiul GOLD {g})"},
}


# ----------------------------------------------------------------------------- rules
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


def group_counts(groups: tuple[str, ...]) -> tuple[int, ...]:
    return tuple(sum(COPDGENE_COUNTS[g][i] for g in groups) for i in range(len(GRADES)))


def median_grade(counts: tuple[int, ...]) -> int:
    """Lowest grade whose cumulative share reaches 50 %."""
    total, run = sum(counts), 0
    for i, c in enumerate(counts):
        run += c
        if run * 2 >= total:
            return i
    return len(counts) - 1


def distribution(counts: tuple[int, ...]) -> dict[str, float]:
    total = sum(counts)
    return {name: round(c / total, 3) for name, c in zip(GRADES, counts)}


def evidence_group(q: Questionnaire) -> tuple[tuple[str, ...] | None, str]:
    """(COPDGene rows used, basis). None = outside the studied range."""
    if q.spirometry is not None:
        g = gold_grade(q.spirometry)
        if g is not None:
            return (f"GOLD{g}",), f"spirometry_gold_{g}"
        if q.spirometry.fev1_pct_predicted < 80:
            return ("PRISm",), "spirometry_prism"
        return ("GOLD0",), "spirometry_no_obstruction"
    if q.copd:
        return ("GOLD1", "GOLD2", "GOLD3", "GOLD4"), "questionnaire_copd"
    if pack_years(q) < COPDGENE_MIN_PACK_YEARS:
        return None, "questionnaire_low_exposure"
    return tuple(COPDGENE_COUNTS), "questionnaire"


def start_grade(q: Questionnaire) -> tuple[float, str]:
    """Return (g0, basis). basis says which rule was used, for the UI and the thesis."""
    rows, basis = evidence_group(q)
    if rows is None:
        return 0.0, basis
    return float(median_grade(group_counts(rows))), basis


def within_evidence(q: Questionnaire) -> bool:
    lo, hi = COPDGENE_AGE_RANGE
    return lo <= q.age <= hi and pack_years(q) >= COPDGENE_MIN_PACK_YEARS


def grade_rate(q: Questionnaire, scenario: str) -> float | None:
    """Grades per year, or None if the scenario does not apply."""
    if scenario not in GRADE_RATE:
        raise ValueError(f"unknown scenario: {scenario}")
    if q.smoking_status == "former":
        return None if scenario == "increase" else FORMER_SMOKER_RATE
    return GRADE_RATE[scenario]


def grade_at(g0: float, t: float, rate: float) -> float:
    if t < 0:
        raise ValueError("t must be >= 0")
    return min(MAX_GRADE, g0 + rate * t)


def stage_from_grade(g: float) -> float:
    return g * MAX_STAGE / MAX_GRADE


def morph_weights(s: float) -> dict[str, float]:
    return {name: round(min(max(s - i, 0.0), 1.0), 4) for i, name in enumerate(MORPH_TARGETS)}


def grade_index(g: float) -> int:
    return min(int(g + 1e-9), len(GRADES) - 1)


def grade_name(g: float, lang: str) -> str:
    return GRADE_NAMES[lang][grade_index(g)]


def build_visual(q: Questionnaire, years: tuple[int, ...] = YEARS) -> dict:
    """Everything the 3D viewer needs. Facts for the viewer come only from here."""
    lang = q.language
    g0, basis = start_grade(q)
    rows, _ = evidence_group(q)
    former = q.smoking_status == "former"
    scenarios = {}
    for name in GRADE_RATE:
        rate = grade_rate(q, name)
        # a former smoker has one path in the scenario engine, shown once as "stay smoke-free"
        if rate is None or (former and name == "continue"):
            continue
        pts = []
        for t in years:
            g = grade_at(g0, t, rate)
            s = stage_from_grade(g)
            pts.append({"year": t, "grade": round(g, 4), "grade_name": grade_name(g, lang),
                        "fleischner": GRADES[grade_index(g)], "stage": round(s, 4),
                        "morph": morph_weights(s)})
        label = FORMER_LABEL[lang] if former else SCENARIO_LABELS[lang][name]
        scenarios[name] = {"label": label, "grades_per_year": round(rate, 4),
                           "years_per_grade": round(1 / rate, 1), "points": pts}
    return {
        "kind": "illustration",
        "language": lang,
        "scale": "fleischner_centrilobular_emphysema",
        "grades": list(GRADES),
        "grade_names": list(GRADE_NAMES[lang]),
        "start_grade": g0,
        "start_stage": stage_from_grade(g0),
        "start_basis": basis,
        "start_basis_text": basis_text(basis, lang),
        "start_group_distribution": distribution(group_counts(rows)) if rows else None,
        "within_evidence_range": within_evidence(q),
        "pack_years": round(pack_years(q), 1),
        "max_grade": MAX_GRADE,
        "max_stage": MAX_STAGE,
        "morph_targets": list(MORPH_TARGETS),
        "scenarios": scenarios,
        "watermark": WATERMARK[lang],
        "legend": LEGEND[lang],
        "sources": [
            "Lynch DA et al. Radiology 2015;277(1):192-205 (Fleischner grades)",
            "El Kaddouri B et al. Radiology 2021;298(2):441-449 (grades by GOLD group)",
            "Oh AS et al. Radiology 2022;304(3):672-679 (5-year grade progression)",
            "Scanlon PD et al. Am J Respir Crit Care Med 2000;161:381-390 (Lung Health Study)",
            "Fletcher C, Peto R. BMJ 1977;1:1645-1648 (lost function is not regained)",
        ],
        "design_choices": [
            "26 % of smokers gaining a grade in 5 years is read as 0.26 grades per 5 years",
            "continuing smokers progress 2x faster than quitters (from FEV1 decline, not CT)",
            "same pace for 'increase' as for 'continue' (no source for faster)",
            "start grade = median of the matching COPDGene group, not a personal estimate",
            "3D morph shapes are still artistic (version 1); only their amount follows the grade",
        ],
    }
