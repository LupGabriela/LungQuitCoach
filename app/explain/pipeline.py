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


# What the LLM is told about each marker. Only the 5-year scenario values are offered,
# as in the template; the other markers stay valid but would only distract a small model.
MARKER_MEANING = {
    "plco.display": "the person's risk of lung cancer today",
    "plco.horizon": "the time period of that risk; write it after \"the next\"",
    "plco.horizon_adj": "the same time period as a description of the word risk or chance",
    "scen.quit_now.y5": "the risk if the person {quit}, calculated again later",
    "scen.quit_now.y5.when": "when that risk is calculated again; already contains \"in\"",
    "scen.continue.y5": "the risk if the person keeps smoking, calculated again later",
    "scen.continue.y5.when": "when that risk is calculated again; already contains \"in\"",
    "xray.flagged_list": "the items that the computer model flagged on the X-ray",
}
EXAMPLE = {
    "en": {"risk": "Over the next {plco.horizon}, your estimated chance of lung cancer is {plco.display}.",
           "current": "If you stop smoking now, your {plco.horizon_adj} chance {scen.quit_now.y5.when} "
                      "would be {scen.quit_now.y5}, lower than if you keep smoking. If you keep "
                      "smoking, it would be {scen.continue.y5} {scen.continue.y5.when}.",
           "former": "If you stay smoke-free, your {plco.horizon_adj} chance "
                     "{scen.quit_now.y5.when} would be {scen.quit_now.y5}.",
           "xray": "The computer model flagged these items on your X-ray: {xray.flagged_list}. "
                   "A doctor should look at the image.",
           "end": "These are estimates from a model, not a diagnosis."},
    "ro": {"risk": "În următorii {plco.horizon}, riscul tău estimat de cancer pulmonar este {plco.display}.",
           "current": "Dacă te oprești acum din fumat, riscul {plco.horizon_adj}, calculat din nou "
                      "{scen.quit_now.y5.when}, ar fi {scen.quit_now.y5}, mai mic decât dacă ai "
                      "fuma în continuare. Dacă vei continua să fumezi, același risc ar fi "
                      "{scen.continue.y5}, calculat {scen.continue.y5.when}.",
           "former": "Dacă rămâi nefumător, riscul {plco.horizon_adj}, calculat din nou "
                     "{scen.quit_now.y5.when}, ar fi {scen.quit_now.y5}.",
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


def build_prompt(result: dict, feedback: list[str] | None = None) -> str:
    current = result["smoking_status"] == "current"
    # for a former smoker both scenarios mean "stays smoke-free", so only one is offered
    facts = {"smoking_status": result["smoking_status"]}
    if current:
        facts["risk_if_they_quit_now"] = result["direction"]["quit_now"] + " than if they continue"
        facts["risk_if_they_continue"] = result["direction"]["continue"] + " than today"
    allowed = allowed_markers(result)
    markers = [f"{{{m}}} = " + meaning.replace("{quit}", "stops smoking now" if current
                                               else "stays smoke-free")
               for m, meaning in MARKER_MEANING.items()
               if m in allowed and (current or not m.startswith("scen.continue"))]
    prompt = ("LANGUAGE: " + ("English" if result["language"] == "en" else "Romanian (română)")
              + "\nFACTS: " + json.dumps(facts) + "\nMARKERS:\n" + "\n".join(markers)
              + "\nEXAMPLE:\n" + example(result))
    if feedback:
        prompt += "\nYour previous draft was rejected for: " + "; ".join(feedback[:10])
    return prompt


def explain(result: dict, llm: LLM | None) -> Explanation:
    attempts = 0
    last: list[str] = []
    if llm is not None:
        for _ in range(MAX_ATTEMPTS):
            attempts += 1
            try:
                draft = llm.generate(build_prompt(result, last or None))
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
