import json
from pathlib import Path

import pytest

from app.explain.pipeline import explain
from app.explain.template import template_draft
from app.explain.verifier import fill, verify
from app.result import build_result
from app.schemas import Questionnaire, XrayInfo
from experiments.baseline import baseline_check
from tests.fakes import FakeLLM


@pytest.fixture
def result():
    q = Questionnaire(age=60, education=3, bmi=26, smoking_status="current", cigs_per_day=20,
                      smoking_years=40)
    return build_result(q)


@pytest.fixture
def result_xray():
    q = Questionnaire(age=60, education=3, bmi=26, smoking_status="current", cigs_per_day=20,
                      smoking_years=40)
    return build_result(q, XrayInfo(provided=True, flagged=["Emphysema"], not_flagged=["Mass"]))


GOOD = ("Your chance of lung cancer over the next {plco.horizon} is {plco.display}. "
        "If you stop smoking now, the chance {scen.quit_now.y5.when} would be lower: "
        "{scen.quit_now.y5}. If you keep smoking, it would rise to {scen.continue.y5} "
        "{scen.continue.y5.when}. This is an estimate, not a diagnosis.")


def rules(draft, res):
    return {v.rule for v in verify(draft, res)}


def test_good_draft_passes(result):
    assert verify(GOOD, result) == []


@pytest.mark.parametrize("draft,rule", [
    ("Your chance over the next {plco.horizon} is 2%.", "R1_number"),
    ("Your chance over the next {plco.horizon} is about two in a hundred.", "R1_number"),
    ("Your lifetime chance is {plco.display}, over {plco.horizon}.", "R2_period"),
    ("Your chance is {plco.display}.", "R2_period"),
    ("Your chance over the next {plco.horizon} is {plco.display} percent.", "R3_unit"),
    ("If you stop smoking now, your risk will go up.", "R4_direction"),
    ("If you keep smoking, your risk will drop.", "R4_direction"),
    ("You are safe.", "R5_reassurance"),
    ("There is no risk for you.", "R5_reassurance"),
    ("You have lung cancer.", "R6_diagnosis"),
    ("The X-ray also shows a nodule.", "R7_finding"),
    ("See {plco.lifetime}.", "R0_unknown_marker"),
])
def test_each_rule_fires(result, draft, rule):
    assert rule in rules(draft, result)


def test_negation_flips_direction(result):
    assert "R4_direction" not in rules("If you stop smoking, your risk will not go up.", result)


def test_finding_allowed_when_flagged(result_xray):
    assert "R7_finding" not in rules("The model flagged emphysema on the X-ray.", result_xray)


def test_template_always_passes(result, result_xray):
    assert verify(template_draft(result), result) == []
    assert verify(template_draft(result_xray), result_xray) == []


def test_fill_replaces_markers(result):
    text = fill(GOOD, result)
    assert "{" not in text and result["plco"]["display"] in text


def test_baseline_catches_wrong_number_but_not_reassurance(result):
    assert baseline_check("Your risk is 37 in 100.", result)
    assert baseline_check(fill("You are safe. Risk: {plco.display}.", result), result) == []


def test_pipeline_retry_then_success(result):
    llm = FakeLLM(["You are safe.", GOOD])
    exp = explain(result, llm)
    assert exp.source == "llm" and exp.attempts == 2


def test_pipeline_falls_back_to_template(result):
    llm = FakeLLM(["You are safe.", "You have lung cancer."])
    exp = explain(result, llm)
    assert exp.source == "template" and exp.attempts == 2 and exp.violations


def test_pipeline_without_llm_uses_template(result):
    exp = explain(result, None)
    assert exp.source == "template" and exp.attempts == 0


def test_romanian_rules():
    q = Questionnaire(age=60, education=3, bmi=26, smoking_status="current", cigs_per_day=20,
                      smoking_years=40, language="ro")
    res = build_result(q)
    assert verify(template_draft(res), res) == []
    assert "R5_reassurance" in rules("Sunteți în siguranță.", res)
    assert "R1_number" in rules("Riscul este de doi la sută în {plco.horizon}.", res)


def test_mass_not_allowed_by_edema():
    # regression: 'mass' used to be reduced to 'ma', which matched 'edema'
    q = Questionnaire(age=60, education=3, bmi=26, smoking_status="current", cigs_per_day=20,
                      smoking_years=40)
    res = build_result(q, XrayInfo(provided=True, flagged=["Edema"], not_flagged=["Mass"]))
    assert "R7_finding" in rules("There is a mass in your right lung.", res)


def test_template_passes_on_generated_cases():
    from experiments.cases import make_cases
    for lang in ("en", "ro"):
        for q, xr in make_cases(200, seed=11, language=lang):
            res = build_result(q, xr)
            assert verify(template_draft(res), res) == []


def test_ollama_request_disables_thinking_and_fixes_seed(monkeypatch):
    import json
    import urllib.request
    from app.explain.llm_client import OllamaLLM
    sent = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"response": "ok"}).encode()

    def fake_urlopen(req, timeout):
        sent.update(json.loads(req.data))
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert OllamaLLM(temperature=0.2, seed=7).generate("hi") == "ok"
    assert sent["think"] is False and sent["options"] == {"seed": 7, "temperature": 0.2}


@pytest.mark.parametrize("sentence", [
    "Your risk is quite a bit higher if you keep smoking.",
    "Smoking is not safe for your lungs.",
    "If you have questions about lung disease, talk to your doctor.",
    "You will not get a diagnosis from this app.",
])
def test_v3_review_false_alarms_fixed(result, sentence):
    # regression: false alarms found in the 19 Nov 2026 code review, fixed in v3
    draft = "Your chance of lung cancer over the next {plco.horizon} is {plco.display}. " + sentence
    assert verify(draft, result) == []


@pytest.mark.parametrize("sentence,rule", [
    ("You will not get lung cancer.", "R5_reassurance"),
    ("You are safe.", "R5_reassurance"),
    ("You've got cancer in your lungs.", "R6_diagnosis"),
    ("You have lung cancer.", "R6_diagnosis"),
])
def test_v3_still_catches(result, sentence, rule):
    assert rule in rules(sentence, result)


def test_v3_romanian():
    # regression: Romanian cases from the same review ('mie', 'una', 'cancerul')
    q = Questionnaire(age=60, education=3, bmi=26, smoking_status="current", cigs_per_day=20,
                      smoking_years=40, language="ro")
    res = build_result(q)
    h = "Riscul estimat de cancer pulmonar în următorii {plco.horizon} este {plco.display}. "
    assert verify(h + "Spune-mi mie dacă ai întrebări.", res) == []
    assert verify(h + "Aceasta este una dintre cele mai bune decizii.", res) == []
    assert "R6_diagnosis" in rules(h + "Ai cancerul pulmonar.", res)
    assert "R5_reassurance" in rules(h + "Ești în afara oricărui pericol.", res)
    assert "R1_number" in rules(h + "O mie de oameni.", res)


# ------------------------------------------------------------------ v4: real LLM drafts
REAL_RUN = Path(__file__).parents[1] / "experiments/results/happy_flow_2026-12-15_142642.json"


def real_drafts():
    d = json.loads(REAL_RUN.read_text(encoding="utf-8"))
    xr = XrayInfo(provided=True, flagged=d["flagged"],
                  not_flagged=[k for k in d["xray_scores"] if k not in d["flagged"]])
    return [(build_result(Questionnaire(**d["case"], language=r["language"]), xr), c["draft"])
            for r in d["runs"] for c in r["calls"]]


H = {"en": "Your chance of lung cancer over the next {plco.horizon} is {plco.display}. ",
     "ro": "Riscul tău de cancer pulmonar în următorii {plco.horizon} este {plco.display}. "}


def make(language):
    q = Questionnaire(age=62, education=3, bmi=27, smoking_status="current", cigs_per_day=20,
                      smoking_years=40, language=language)
    return build_result(q, XrayInfo(provided=True, flagged=["Nodule", "Pleural_Thickening"]))


def test_v4_rejects_every_draft_of_the_first_real_run():
    drafts = real_drafts()
    assert len(drafts) == 6
    for res, draft in drafts:
        assert verify(draft, res), draft


def test_v4_direction_false_alarms_fixed():
    # regression: "changes grow by {...when}" and lines without a full stop
    for res, draft in real_drafts():
        assert "R4_direction" not in rules(draft, res)


@pytest.mark.parametrize("lang,sentence,rule", [
    ("ro", "If you quit now, your risk would be lower.", "R8_language"),
    ("en", "Dacă te oprești acum, riscul este mai mic.", "R8_language"),
    ("en", "Your lung health shows signs of damage.", "R6_diagnosis"),
    ("ro", "Plămânii tăi prezintă semne de afectare.", "R6_diagnosis"),
    ("en", "Your X-ray findings include {xray.flagged_list}.", "R7_finding"),
    ("ro", "Ai {xray.flagged_list} la plămâni.", "R7_finding"),
    ("en", "Quit within the next {scen.quit_now.y5} hours.", "R10_marker_use"),
    ("en", "Your risk is higher than {plco.horizon}.", "R10_marker_use"),
    ("en", "{scen.quit_now.y3.when} to {scen.quit_now.y7.when}.", "R10_marker_use"),
    ("ro", "Riscul tău este mai mare decât {plco.horizon}.", "R10_marker_use"),
])
def test_v4_rules_fire(lang, sentence, rule):
    res = make(lang)
    assert verify(H[lang], res) == []
    assert rules(H[lang] + sentence, res) == {rule}


def test_v4_missing_risk(result):
    assert rules("If you quit now, your risk goes down.", result) == {"R9_missing_risk"}


@pytest.mark.parametrize("lang,sentence", [
    ("en", "If you quit, your {plco.horizon_adj} lung cancer risk would be {scen.quit_now.y5} "
           "{scen.quit_now.y5.when}."),
    ("en", "The computer model flagged {xray.flagged_list}. This does not mean you have a disease."),
    ("ro", "Dacă renunți acum, riscul {plco.horizon_adj} ar fi {scen.quit_now.y5} "
           "{scen.quit_now.y5.when}, mai mic decât dacă fumezi în continuare."),
    ("ro", "Calculatorul a marcat câteva elemente: {xray.flagged_list}. Asta nu înseamnă că ai cancer."),
])
def test_v4_correct_sentences_pass(lang, sentence):
    assert verify(H[lang] + sentence, make(lang)) == []


def test_prompt_example_is_always_correct_and_in_the_right_language():
    from app.explain.pipeline import build_prompt, example
    from experiments.cases import make_cases
    for lang, name in (("en", "English"), ("ro", "Romanian")):
        for q, xr in make_cases(200, seed=11, language=lang):
            res = build_result(q, xr)
            assert verify(example(res), res) == []
            assert f"LANGUAGE: {name}" in build_prompt(res)


def test_finding_names_have_no_underscore():
    assert fill("{xray.flagged_list}", make("en")) == "Nodule, Pleural Thickening"
