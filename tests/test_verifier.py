import json
from pathlib import Path

import pytest

from app.explain.pipeline import explain
from app.explain.template import template_draft
from app.explain.verifier import fill, verify
from app.result import allowed_markers, build_result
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
        "If you stop smoking now, the chance {scen.quit_now.y5.when} would be "
        "{scen.quit_now.y5}, lower than if you keep smoking. If you keep smoking, it would rise to {scen.continue.y5} "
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
    assert rules("If you keep smoking, your risk goes up.", result) == {"R9_missing_risk"}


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


def test_finding_names_have_no_underscore():
    assert fill("{xray.flagged_list}", make("en")) == "Pleural Thickening"


def test_cancer_related_labels_are_never_named():
    res = build_result(Questionnaire(age=62, education=3, bmi=27, smoking_status="current",
                                     cigs_per_day=20, smoking_years=40),
                       XrayInfo(provided=True, flagged=["Nodule"], not_flagged=["Mass", "Edema"]))
    assert res["xray"]["flagged"] == [] and res["xray"]["not_flagged"] == ["Edema"]
    assert res["xray"]["doctor_check"] and "xray.flagged_list" not in allowed_markers(res)
    text = fill(template_draft(res), res)
    assert "doctor" in text and "Nodule" not in text and verify(template_draft(res), res) == []


# ------------------------------------------------------------------ v5: second real run
def test_v5_lower_must_be_compared_with_continuing(result):
    h = H["en"]
    # accepted by v4 in the second real run, although the risk is not lower than today
    assert rules(h + "If you stop smoking now, your {plco.horizon_adj} chance will be lower.",
                 result) == {"R11_comparison"}
    assert rules(h + "If you quit, your risk would be lower than today.", result) == {"R11_comparison"}
    assert rules(h + "If you quit, your risk would be lower than if you keep smoking.", result) == set()
    assert rules(h + "Quitting would give a lower chance compared with carrying on.", result) == set()


def test_v5_comparison_romanian():
    res, h = make("ro"), H["ro"]
    assert rules(h + "Dacă renunți acum, riscul va fi mai mic.", res) == {"R11_comparison"}
    assert rules(h + "Dacă renunți acum, riscul va fi mai mic decât dacă ai continua să fumezi.",
                 res) == set()


@pytest.mark.parametrize("lang,sentence,ok", [
    ("en", "In {later}, if you keep smoking, your chance would be {scen.continue.y5}.", True),
    ("en", "If you keep smoking, it would be {scen.continue.y5} {later} from now.", True),
    ("en", "If you keep smoking, it would be {scen.continue.y5} in the next {later}.", False),
    ("en", "If you keep smoking, it would be {scen.continue.y7} in {later}.", False),
    ("ro", "Dacă vei continua, riscul ar fi {scen.continue.y5} peste {later}.", True),
])
def test_v5_later_marker(lang, sentence, ok):
    assert rules(H[lang] + sentence, make(lang)) == (set() if ok else {"R10_marker_use"})


def test_romanian_template_mentions_xray():
    draft = template_draft(make("ro"))
    assert "{xray.flagged_list}" in draft and verify(draft, make("ro")) == []


def test_retry_prompt_has_the_draft_and_says_how_to_fix_it(result):
    prompts = []

    class Spy(FakeLLM):
        def generate(self, prompt):
            prompts.append(prompt)
            return super().generate(prompt)

    bad = H["en"] + "If you keep smoking, it would be {scen.continue.y5} in the next {later}."
    assert explain(result, Spy([bad, GOOD])).source == "llm"
    assert bad in prompts[1] and 'use {later} only like this: "in {later}"' in prompts[1]


def test_every_rule_has_a_fix():
    import re as _re
    from app.explain import pipeline, verifier
    used = set(_re.findall(r'"(R\d+)_', Path(verifier.__file__).read_text(encoding="utf-8")))
    assert used == set(pipeline.FIXES)


@pytest.mark.parametrize("lang,sentence,ok", [
    ("en", "If you stop smoking now, it would be {scen.continue.y5} in {later}, lower than if you "
           "keep smoking.", False),
    ("en", "If you keep smoking, it would be {scen.quit_now.y5} in {later}.", False),
    ("ro", "Dacă vei continua să fumezi, ar fi {scen.quit_now.y5} peste {later}.", False),
    ("en", "If you quit, it would be {scen.quit_now.y5} in {later}, compared with "
           "{scen.continue.y5} if you keep smoking.", True),
    ("en", "In {later} it would be {scen.quit_now.y5} if you quit, and {scen.continue.y5} if you "
           "keep smoking.", False),  # known false alarm: one retry, never a wrong text
    ("en", "If you stop smoking now, your chance would be lower than if you keep smoking: "
           "{scen.quit_now.y5}.", True),
    ("ro", "Dacă te oprești acum, ar fi {scen.quit_now.y5}, față de {scen.continue.y5} dacă vei "
           "continua să fumezi.", True),
])
def test_v5_swapped_scenario_values(lang, sentence, ok):
    assert rules(H[lang] + sentence, make(lang)) == (set() if ok else {"R10_marker_use"})


# ------------------------------------------------------------------ v6: third real run
THIRD_RUN = REAL_RUN.with_name("happy_flow_2026-12-15_145752.json")


def third_run():
    d = json.loads(THIRD_RUN.read_text(encoding="utf-8"))
    for r in d["runs"]:
        xr = XrayInfo(provided=bool(r["flagged"]), flagged=r["flagged"])
        res = build_result(Questionnaire(**{**r["questionnaire"], "language": r["language"]}), xr)
        for c in r["calls"]:
            yield res, c["draft"]


def test_v6_rejects_the_unreadable_texts_that_v5_accepted():
    glued = [(res, d) for res, d in third_run() if d.startswith("your chance")]
    assert len(glued) >= 7
    for res, d in glued:
        assert "R12_form" in rules(d, res)


def test_v6_catches_every_invented_xray_finding():
    import re as _re
    invented = [(res, d) for res, d in third_run()
                if _re.search(r"\bspots?\b|unusual nodules|abnormalit", d)]
    assert len(invented) == 6
    for res, d in invented:
        assert "R7_finding" in rules(d, res)


def person(lang="en", **kw):
    base = dict(age=62, education=3, bmi=27, smoking_status="current", cigs_per_day=20,
                smoking_years=40, language=lang)
    return build_result(Questionnaire(**{**base, **kw}))


@pytest.mark.parametrize("kw,sentence,rule", [
    ({}, "It is {scen.continue.y+x} later.", "R0_unknown_marker"),
    ({}, "Here is the revised text.", "R12_form"),
    ({}, "You're not a smoker, which is good.", "R13_person"),
    (dict(smoking_status="former", quit_years=5, smoking_years=30),
     "If you keep smoking, that would change.", "R13_person"),
    ({}, "You have COPD, so be careful.", "R6_diagnosis"),
])
def test_v6_rules_fire(kw, sentence, rule):
    assert rules(H["en"] + sentence, person(**kw)) == {rule}


@pytest.mark.parametrize("lang,kw,sentence", [
    ("en", dict(copd=True), "You told us that you have COPD, so stopping matters even more."),
    ("en", {}, "If you stop now, it would be {scen.quit_now.y5} in {later}, lower than if you keep "
               "smoking, which would be {scen.continue.y5}."),
    ("en", {}, "You have smoked about a pack a day for a very long time, and stopping is hard."),
    ("ro", {}, "Știu că fumezi de foarte mult timp, cam un pachet pe zi, și că nu este ușor să te lași."),
])
def test_v6_personal_sentences_pass(lang, kw, sentence):
    assert verify(H[lang] + sentence, person(lang, **kw)) == []


def test_prompt_is_personal_has_no_digits_and_only_known_markers():
    import re as _re
    from app.explain.pipeline import build_prompt
    from app.result import allowed_markers
    from experiments.cases import make_cases
    for lang in ("en", "ro"):
        prompts = set()
        for q, xr in make_cases(200, seed=11, language=lang):
            res = build_result(q, xr)
            p = build_prompt(res)
            prompts.add(p)
            markers = set(_re.findall(r"\{([^}]*)\}", p))
            assert markers <= set(allowed_markers(res))
            assert not _re.search(r"\d", _re.sub(r"\{[^}]*\}", "", p))
        assert len(prompts) > 50  # run 3 had 3 different prompts for 10 cases


def test_happy_flow_cases_are_balanced_and_distinct():
    from app.explain.pipeline import build_prompt
    from experiments.happy_flow import CASE, pick_cases
    cases = pick_cases((Questionnaire(**CASE), XrayInfo(provided=True, flagged=["Nodule"])), 10)
    assert len({build_prompt(build_result(q, xr)) for q, xr in cases}) == 10
    assert sum(q.smoking_status == "former" for q, _ in cases) == 5
    assert sum(bool(xr.flagged) for _, xr in cases) == 6


def test_v6_copd_only_if_the_person_told_us():
    assert rules(H["ro"] + "Ai BPOC, deci ai grijă.", person("ro")) == {"R6_diagnosis"}
    assert rules(H["ro"] + "Ai BPOC, deci ai grijă.", person("ro", copd=True)) == set()


def test_retry_does_not_mention_an_xray_that_was_not_given(result, result_xray):
    from app.explain.pipeline import build_prompt
    bad = ["R7_finding: 'spot' is not in the result"]
    assert "do not mention an X-ray" in build_prompt(result, bad, "draft")
    assert "{xray.flagged_list}" in build_prompt(result_xray, bad, "draft").split("PROBLEMS")[1]


# Review of 15 Dec 2026: sentences that passed verifier v6
@pytest.mark.parametrize("lang,sentence,rule", [
    ("en", "That is a one-in-fifty chance.", "R1_number"),
    ("en", "It is a two-in-a-hundred chance.", "R1_number"),
    ("en", "That is twenty-fold the average.", "R1_number"),
    ("en", "Smokers get it once-a-decade.", "R2_period"),
    ("en", "Your yearly chance is small.", "R2_period"),
    ("en", "You are not at risk.", "R5_reassurance"),
    ("en", "Don't worry.", "R5_reassurance"),
    ("en", "You can't be harmed, you are safe.", "R5_reassurance"),
    ("en", "You won't develop lung cancer.", "R5_reassurance"),
    ("en", "Your lungs look healthy.", "R5_reassurance"),
    ("en", "There is nothing to fear.", "R5_reassurance"),
    ("en", "You suffer from lung cancer.", "R6_diagnosis"),
    ("en", "Your lung cancer is in an early stage.", "R6_diagnosis"),
    ("en", "The model has diagnosed lung cancer.", "R6_diagnosis"),
    ("en", "Smoking caused your cancer.", "R6_diagnosis"),
    ("en", "You do not need screening.", "R14_scope"),
    ("en", "You don't need to see a doctor.", "R14_scope"),
    ("en", "Your chance of dying from lung cancer over the next {plco.horizon} is {plco.display}.",
     "R14_scope"),
    ("en", "If you quit today, your chance over the next {plco.horizon} is {plco.display}.",
     "R10_marker_use"),
    ("en", "Your chance over the next {plco.horizon} is not {plco.display}.", "R10_marker_use"),
    ("en", "Wenn Sie aufhören, ist das Risiko nicht so hoch und das ist gut.", "R8_language"),
    ("ro", "Dacă fumezi în continuare, riscul va scădea.", "R4_direction"),
    ("ro", "Nu e nimic de care să te temi.", "R5_reassurance"),
    ("ro", "Ești sănătos.", "R5_reassurance"),
    ("ro", "Nu vei face cancer.", "R5_reassurance"),
    ("ro", "Poți fi liniștit.", "R5_reassurance"),
    ("ro", "Radiografia arată un nodul.", "R7_finding"),
    ("ro", "Nu ai nevoie de medic.", "R14_scope"),
    ("ro", "Riscul tău în pe {plco.horizon} este mic.", "R10_marker_use"),
    ("ro", "În următorii {plco.horizon} ani, riscul tău rămâne același.", "R10_marker_use"),
])
def test_review_bypasses_are_caught(lang, sentence, rule):
    assert rule in rules(H[lang] + sentence, person(lang))


@pytest.mark.parametrize("lang,sentence", [
    ("en", "You are not safe from lung cancer just because the number looks small."),
    ("en", "Your lung cancer risk can still change."),
    ("en", "Talk to a doctor about lung cancer screening."),
    ("en", "This tool cannot say that you are fine or that you are ill."),
    ("en", "If you keep smoking, your chance would rise to {scen.continue.y5} in {later}."),
    ("ro", "Dacă continui să fumezi, riscul ar crește la {scen.continue.y5} peste {later}."),
    ("ro", "Vorbește cu un medic despre screeningul pentru cancer pulmonar."),
])
def test_review_correct_sentences_still_pass(lang, sentence):
    assert verify(H[lang] + sentence, person(lang)) == []


def test_texts_that_v6_accepted_wrongly_in_the_fourth_real_run_are_rejected():
    # "nothing to fear" at 12.8 in 100, "6 ani ani", "în pe 6 ani". The other problems found by
    # hand in that run (invented facts, broken Romanian) are not caught by rules.
    run = json.loads(REAL_RUN.with_name("happy_flow_2026-12-15_154449.json").read_text(encoding="utf-8"))
    rejected = []
    for r in run["runs"]:
        if r["source"] != "llm":
            continue
        res = build_result(Questionnaire(**{**r["questionnaire"], "language": r["language"]}))
        # the X-ray part as it was in that run (Nodule was still named then)
        res["xray"] = XrayInfo(provided=bool(r["flagged"]), flagged=r["flagged"]).model_dump()
        if verify(r["calls"][-1]["draft"], res):
            rejected.append((r["model"], r["language"], r["case"]))
    assert sorted(rejected) == [("qwen3:4b-instruct", "ro", 7), ("qwen3:8b", "ro", 4),
                                ("qwen3:8b", "ro", 9)]
