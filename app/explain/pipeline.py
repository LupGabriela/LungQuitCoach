"""Explanation pipeline: LLM draft -> verifier -> one retry -> fixed template."""
from __future__ import annotations

import json

from ..result import allowed_markers
from ..schemas import Explanation
from .llm_client import LLM
from .template import template_draft
from .verifier import fill, verify

MAX_ATTEMPTS = 2  # first try + one retry
SAFE_MINIMAL = ("Your estimated chance of lung cancer over the next {plco.horizon} is "
                "{plco.display}. This is an estimate from a model, not a diagnosis.")


# The phrase each marker belongs in. Short phrases, not a full example text: in the second
# run with real LLMs, the drafts were 77-100% copies of the example.
# Only the 5-year scenario values are offered, as in the template; the other markers stay
# valid but would only distract a small model.
PHRASES = {
    "plco.display": {"en": "your chance of lung cancer is {plco.display}",
                     "ro": "riscul tău de cancer pulmonar este {plco.display}"},
    "plco.horizon": {"en": "over the next {plco.horizon}", "ro": "în următorii {plco.horizon}"},
    "plco.horizon_adj": {"en": "your {plco.horizon_adj} chance", "ro": "riscul {plco.horizon_adj}"},
    "later": {"en": "in {later}", "ro": "peste {later}"},
    "scen.quit_now.y5": {"en": "if you stop smoking now, it would be {scen.quit_now.y5}",
                         "ro": "dacă te oprești acum din fumat, ar fi {scen.quit_now.y5}"},
    "scen.continue.y5": {"en": "if you keep smoking, it would be {scen.continue.y5}",
                         "ro": "dacă vei continua să fumezi, ar fi {scen.continue.y5}"},
    "xray.flagged_list": {"en": "the computer model flagged {xray.flagged_list}",
                          "ro": "modelul de calculator a semnalat {xray.flagged_list}"},
}
FORMER_PHRASE = {"en": "if you stay smoke-free, it would be {scen.quit_now.y5}",
                 "ro": "dacă rămâi nefumător, ar fi {scen.quit_now.y5}"}
COMPARE_PHRASE = {"en": "lower than if you keep smoking", "ro": "mai mic decât dacă ai continua să fumezi"}

# What to do about each broken rule. The LLM gets this with its rejected draft.
FIXES = {
    "R0": "use only the markers in the list",
    "R1": "remove every number and number word; use the markers",
    "R2": 'in the sentence with {plco.display}, also write "PHRASE:plco.horizon" and no other period',
    "R3": "do not write percent, odds or times; the marker already contains the unit",
    "R4": "say it in the direction given in FACTS",
    "R5": "do not reassure; only say that these are estimates",
    "R6": "do not say or suggest that the person has or does not have a disease or damage",
    "R7": 'name X-ray items only like this: "PHRASE:xray.flagged_list"',
    "R8": "write every sentence in LANGUAGE",
    "R9": 'add this: "PHRASE:plco.display"',
    "R10": "use each marker only inside its phrase from the list",
    "R11": 'write "COMPARE"',
}
# Only for comparing prompts (experiments/happy_flow.py --with-example)
EXAMPLE = {
    "en": {"risk": "Over the next {plco.horizon}, your estimated chance of lung cancer is {plco.display}.",
           "current": "If you stop smoking now, your {plco.horizon_adj} chance in {later} would be "
                      "{scen.quit_now.y5}, lower than if you keep smoking. If you keep "
                      "smoking, it would be {scen.continue.y5} in {later}.",
           "former": "If you stay smoke-free, your {plco.horizon_adj} chance "
                     "in {later} would be {scen.quit_now.y5}.",
           "xray": "The computer model flagged these items on your X-ray: {xray.flagged_list}. "
                   "A doctor should look at the image.",
           "end": "These are estimates from a model, not a diagnosis."},
    "ro": {"risk": "În următorii {plco.horizon}, riscul tău estimat de cancer pulmonar este {plco.display}.",
           "current": "Dacă te oprești acum din fumat, riscul {plco.horizon_adj}, calculat din nou "
                      "peste {later}, ar fi {scen.quit_now.y5}, mai mic decât dacă ai "
                      "fuma în continuare. Dacă vei continua să fumezi, același risc ar fi "
                      "{scen.continue.y5}, calculat peste {later}.",
           "former": "Dacă rămâi nefumător, riscul {plco.horizon_adj}, calculat din nou "
                     "peste {later}, ar fi {scen.quit_now.y5}.",
           "xray": "Modelul de calculator a semnalat pe radiografie: {xray.flagged_list}. "
                   "Un medic trebuie să se uite la imagine.",
           "end": "Acestea sunt estimări ale unui model, nu un diagnostic."},
}


def example(result: dict) -> str:
    """One correct draft for this kind of case (language, smoking status, X-ray or not)."""
    ex = EXAMPLE[result["language"]]
    parts = [ex["risk"], ex[result["smoking_status"]]]
    if "xray.flagged_list" in allowed_markers(result):
        parts.append(ex["xray"])
    return " ".join(parts + [ex["end"]])


def _points(result: dict) -> list[str]:
    points = ["the risk today, with its time period"]
    if result["smoking_status"] == "current":
        change = result["direction"]["quit_now"]
        points += ["the risk in {later} if they stop smoking now, and that it is "
                   + (f'{change} than if they keep smoking (write: "'
                      f'{COMPARE_PHRASE[result["language"]]}")' if change == "lower"
                      else f"{change} compared with continuing"),
                   "the risk in {later} if they keep smoking"]
    else:
        points.append("the risk in {later} if they stay smoke-free")
    if "xray.flagged_list" in allowed_markers(result):
        points.append("what the computer model flagged on the X-ray, and that a doctor should look at it")
    return points + ["these are estimates from a model, not a diagnosis"]


def _fix(violation: str, lang: str) -> str:
    """Turn a broken rule into one clear instruction."""
    rule = violation.split("_")[0]
    fix = FIXES.get(rule, "").replace("COMPARE", COMPARE_PHRASE[lang])
    for marker, phrase in PHRASES.items():
        fix = fix.replace(f"PHRASE:{marker}", phrase[lang])
        if rule == "R10" and f"{{{marker}}}" in violation:
            fix = f'use {{{marker}}} only like this: "{phrase[lang]}"'
    return f"- {violation.partition(': ')[2]}. Fix: {fix}."


def build_prompt(result: dict, feedback: list[str] | None = None, draft: str | None = None,
                 with_example: bool = False) -> str:
    lang, current = result["language"], result["smoking_status"] == "current"
    # for a former smoker both scenarios mean "stays smoke-free", so only one is offered
    facts = {"smoking_status": result["smoking_status"]}
    if current:
        facts["risk_if_they_quit_now"] = result["direction"]["quit_now"] + " than if they continue"
        facts["risk_if_they_continue"] = result["direction"]["continue"] + " than today"
    allowed = allowed_markers(result)
    phrases = PHRASES if current else {**PHRASES, "scen.quit_now.y5": FORMER_PHRASE}
    markers = [f'{{{m}}} - write it like this: "{phrase[lang]}"' for m, phrase in phrases.items()
               if m in allowed and (current or not m.startswith("scen.continue"))]
    prompt = ("LANGUAGE: " + ("English" if lang == "en" else "Romanian (română)")
              + "\nFACTS: " + json.dumps(facts) + "\nMARKERS:\n" + "\n".join(markers)
              + "\nPOINTS:\n" + "\n".join(f"- {p}" for p in _points(result)))
    if with_example:
        prompt += "\nEXAMPLE:\n" + example(result)
    if feedback:
        prompt += ("\nYOUR LAST DRAFT WAS REJECTED:\n" + (draft or "") + "\nPROBLEMS:\n"
                   + "\n".join(_fix(f, lang) for f in feedback[:10])
                   + "\nWrite the whole text again with these problems fixed.")
    return prompt


def explain(result: dict, llm: LLM | None, with_example: bool = False) -> Explanation:
    attempts = 0
    last: list[str] = []
    draft = None
    if llm is not None:
        for _ in range(MAX_ATTEMPTS):
            attempts += 1
            try:
                draft = llm.generate(build_prompt(result, last or None, draft, with_example))
            except Exception as exc:  # LLM down -> template
                last = [f"llm_error: {type(exc).__name__}"]
                break
            violations = verify(draft, result)
            if not violations:
                return Explanation(text=fill(draft, result), source="llm", attempts=attempts)
            last = [str(x) for x in violations]
    draft = template_draft(result)
    if verify(draft, result):  # fail closed: should never happen (tested on generated cases)
        draft = SAFE_MINIMAL
    return Explanation(text=fill(draft, result), source="template",
                       attempts=attempts, violations=last)
