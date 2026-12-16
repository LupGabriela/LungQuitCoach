"""Explanation pipeline: LLM draft -> verifier -> one retry -> fixed template."""
from __future__ import annotations

from ..result import allowed_markers
from ..schemas import Explanation
from .llm_client import LLM
from .template import template_draft
from .verifier import fill, verify

MAX_ATTEMPTS = 2  # first try + one retry
SAFE_MINIMAL = ("Your estimated chance of lung cancer over the next {plco.horizon} is "
                "{plco.display}. This is an estimate from a model, not a diagnosis.")


# The phrase each marker belongs in, used to tell the LLM how to fix a misplaced marker.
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
COMPARE_PHRASE = {"en": "lower than if you keep smoking", "ro": "mai mic decât dacă ai continua să fumezi"}

# What to do about each broken rule. The LLM gets this with its rejected draft.
FIXES = {
    "R0": "use only the markers in the tasks, copied exactly",
    "R1": "remove every number and number word; use the markers",
    "R2": 'in the sentence with {plco.display}, also write "PHRASE:plco.horizon" and no other period',
    "R3": "do not write percent, odds or times; the marker already contains the unit",
    "R4": "say lower or higher exactly as in the tasks",
    "R5": "do not reassure; only say that these are estimates",
    "R6": "do not say or suggest that the person has or does not have a disease or damage",
    "R7": 'name X-ray items only like this: "PHRASE:xray.flagged_list"',
    "R8": "write every sentence in the same language as the tasks",
    "R9": 'add this: "PHRASE:plco.display"',
    "R10": "use each marker only as in the tasks",
    "R11": 'write "COMPARE"',
    "R12": "write only the letter, in normal sentences with a capital letter and a full stop",
    "R13": "check in PERSON whether they still smoke",
    "R14": "do not give advice about doctors or screening, and do not write about dying: "
           "the number is the chance of getting lung cancer",
}
# What the LLM is told about the person, and what each sentence must say. The tasks are in
# reported speech and in the language of the text, so they cannot simply be copied. (Run 2: a
# full example was copied word for word. Run 3: short phrases were pasted together.)
PERSON = {
    "en": {"current": "still smokes", "former": "does not smoke any more",
           "smoked": {"very_long": "smoked for a very long time", "some_years": "smoked for some years"},
           "amount": {"few": "a few cigarettes a day", "under_pack": "less than a pack a day",
                      "pack": "about a pack a day", "over_pack": "more than a pack a day"},
           "stopped": {"recently": "stopped recently", "some_years": "stopped some years ago",
                       "long_ago": "stopped a long time ago"},
           "copd": "told us that a doctor found COPD", "family_history": "a close relative had lung cancer"},
    "ro": {"current": "încă fumează", "former": "nu mai fumează",
           "smoked": {"very_long": "a fumat foarte mult timp", "some_years": "a fumat câțiva ani"},
           "amount": {"few": "câteva țigări pe zi", "under_pack": "mai puțin de un pachet pe zi",
                      "pack": "cam un pachet pe zi", "over_pack": "mai mult de un pachet pe zi"},
           "stopped": {"recently": "s-a lăsat recent", "some_years": "s-a lăsat acum câțiva ani",
                       "long_ago": "s-a lăsat de mult timp"},
           "copd": "ne-a spus că un medic i-a găsit BPOC",
           "family_history": "o rudă apropiată a avut cancer pulmonar"},
}
TASKS = {
    "en": {
        "open": "Begin with a kind sentence about this person's own situation.",
        "risk": "Tell them that, over the next {plco.horizon}, their chance of getting lung cancer is "
                "{plco.display}.",
        "quit": "Tell them that if they stop smoking now, their {plco.horizon_adj} chance would be "
                "{scen.quit_now.y5} in {later}, which is COMPARED.",
        "continue": "Tell them that if they keep smoking, it would be {scen.continue.y5} in {later}.",
        "former": "Tell them that if they stay smoke-free, their {plco.horizon_adj} chance would be "
                  "{scen.quit_now.y5} in {later}.",
        "xray": "Tell them that the computer model flagged {xray.flagged_list} on their X-ray, and that "
                "a doctor should look at the image.",
        "xray_check": "Tell them that the computer model marked their X-ray for a doctor to look at. "
                      "Do not name anything on the X-ray.",
        "model": "Explain that these are estimates from a model and not a diagnosis.",
        "end_current": "End with one encouraging sentence about getting help to stop smoking.",
        "end_former": "End with one encouraging sentence about staying smoke-free.",
        "lower": "lower than if they keep smoking", "similar": "about the same as if they keep smoking",
        "higher": "higher than if they keep smoking"},
    "ro": {
        "open": "Începe cu o propoziție caldă despre situația acestei persoane.",
        "risk": "Spune-i că, în următorii {plco.horizon}, riscul său de cancer pulmonar este "
                "{plco.display}.",
        "quit": "Spune-i că, dacă se oprește acum din fumat, riscul {plco.horizon_adj} ar fi "
                "{scen.quit_now.y5} peste {later}, adică COMPARED.",
        "continue": "Spune-i că, dacă va continua să fumeze, ar fi {scen.continue.y5} peste {later}.",
        "former": "Spune-i că, dacă rămâne nefumător, riscul {plco.horizon_adj} ar fi "
                  "{scen.quit_now.y5} peste {later}.",
        "xray": "Spune-i că modelul de calculator a semnalat pe radiografie {xray.flagged_list} și că un "
                "medic trebuie să se uite la imagine.",
        "xray_check": "Spune-i că modelul de calculator a marcat radiografia pentru a fi văzută de un "
                      "medic. Nu numi nimic de pe radiografie.",
        "model": "Explică-i că acestea sunt estimări ale unui model și nu un diagnostic.",
        "end_current": "Încheie cu o propoziție încurajatoare despre ajutorul pentru renunțarea la fumat.",
        "end_former": "Încheie cu o propoziție încurajatoare despre a rămâne nefumător.",
        "lower": "mai mic decât dacă ar continua să fumeze",
        "similar": "cam la fel ca dacă ar continua să fumeze",
        "higher": "mai mare decât dacă ar continua să fumeze"},
}


def _person(result: dict) -> str:
    words, p = PERSON[result["language"]], result["person"]
    parts = [words[result["smoking_status"]], words["smoked"][p["smoked"]], words["amount"][p["amount"]]]
    if p["stopped"]:
        parts.append(words["stopped"][p["stopped"]])
    return "; ".join(parts + [words[k] for k in ("copd", "family_history") if p[k]])


def _tasks(result: dict) -> list[str]:
    t = TASKS[result["language"]]
    tasks = [t["open"], t["risk"]]
    if result["smoking_status"] == "current":
        tasks += [t["quit"].replace("COMPARED", t[result["direction"]["quit_now"]]), t["continue"]]
    else:  # both scenarios mean "stays smoke-free"
        tasks.append(t["former"])
    if "xray.flagged_list" in allowed_markers(result):
        tasks.append(t["xray"])
    elif result["xray"]["provided"] and result["xray"]["doctor_check"]:
        tasks.append(t["xray_check"])
    return tasks + [t["model"], t["end_" + result["smoking_status"]]]


def _fix(violation: str, result: dict) -> str:
    """Turn a broken rule into one clear instruction."""
    lang, rule = result["language"], violation.split("_")[0]
    fix = FIXES.get(rule, "").replace("COMPARE", COMPARE_PHRASE[lang])
    for marker, phrase in PHRASES.items():
        fix = fix.replace(f"PHRASE:{marker}", phrase[lang])
        if rule == "R10" and f"{{{marker}}}" in violation:
            fix = f'use {{{marker}}} only like this: "{phrase[lang]}"'
    if rule == "R7" and "xray.flagged_list" not in allowed_markers(result):
        fix = ("do not name anything on the X-ray; only say that a doctor should look at it"
               if result["xray"]["doctor_check"] else "there are no X-ray items, so do not mention an X-ray")
    return f"- {violation.partition(': ')[2]}. Fix: {fix}."


def build_prompt(result: dict, feedback: list[str] | None = None, draft: str | None = None) -> str:
    lang = result["language"]
    prompt = ("Write the letter in " + ("English" if lang == "en" else "Romanian (română)") + "."
              + "\nPERSON: " + _person(result) + "\nTASKS:\n"
              + "\n".join(f"- {t}" for t in _tasks(result)))
    if feedback:
        prompt += ("\nYOUR LAST DRAFT WAS REJECTED:\n" + (draft or "") + "\nPROBLEMS:\n"
                   + "\n".join(_fix(f, result) for f in feedback[:10])
                   + "\nWrite the whole letter again with these problems fixed.")
    return prompt


def explain(result: dict, llm: LLM | None) -> Explanation:
    attempts = 0
    last: list[str] = []
    draft = None
    if llm is not None:
        for _ in range(MAX_ATTEMPTS):
            attempts += 1
            try:
                draft = llm.generate(build_prompt(result, last or None, draft))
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
