"""Rule-based verifier for LLM explanation drafts.

The LLM writes a DRAFT that contains markers such as {plco.display}; it must not
write numbers itself. The verifier checks the draft against the structured
result BEFORE the markers are filled in. Each rule maps to one error type of the
thesis error taxonomy:

  R0 unknown_marker     marker that does not exist in the structured result
  R1 number             a digit or number word written by the LLM
  R2 period             wrong or missing time period for the risk
  R3 unit               wrong unit (percent, per thousand, odds, "times")
  R4 direction          change described in the wrong direction
  R5 reassurance        false reassurance ("safe", "no risk", ...)
  R6 diagnosis          statement that sounds like a diagnosis
  R7 finding            X-ray finding that is not in the structured result, or that is
                        stated as a fact instead of as a result of the computer model
  R8 language           sentence not written in the language the person chose
  R9 missing_risk       the main result, {plco.display}, is not in the text
  R10 marker_use        marker in a place where its filled-in text makes no sense
  R11 comparison        quitting called "lower" without saying: than if you keep smoking
  R12 form              run-on text without sentences, or the LLM talking about its task
  R13 person            text that contradicts whether the person still smokes

Known limits (reported in the thesis): synonyms that are not in the lists are
missed; negation is handled by the direction, reassurance and finding rules
only; meaning errors that use none of the listed words are not caught (for
example "your risk will return to its current level").

Version history: v1 (E1 run 1), v2 / v2.1 (runs 2-4a), v3 (run 4b),
v4, v5 and v6 (after the first, second and third run with real LLMs, 15 Dec 2026): see git log.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..result import LATER_YEAR, allowed_markers

MARKER_RE = re.compile(r"\{([a-z0-9_.]+)\}")
DIGIT_RE = re.compile(r"\d")

NUMBER_WORDS = {
    "en": ["zero", "two", "three", "four", "five", "six", "seven", "eight", "nine",
           "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
           "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty",
           "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million",
           "half", "twice", "double", "triple", "quarter", "third"],
    "ro": ["zero", "unu", "doi", "două", "trei", "patru", "cinci", "șase", "sase",
           "șapte", "sapte", "opt", "nouă", "noua", "zece", "douăzeci", "sută", "suta",
           "sute", "o mie", "mii", "jumătate", "jumatate", "dublu", "triplu", "sfert"],
}
# v2: "one" is common in normal English ("one person", "no one"), so it counts as
# a number only when used as a quantity ("one in fifty", "one out of", "one percent").
ONE_AS_NUMBER = re.compile(r"(?<![\w-])one(?=\s+(?:in|out|per|of every|hundred|thousand|percent)\b|\s*%)")

PERIOD_PHRASES = {
    "en": ["lifetime", "per year", "each year", "every year", "annual", "annually",
           "next year", "this year", "a decade", "the decade", "per month", "rest of your life",
           "within a year", "one year", "in a year"],
    "ro": ["toată viața", "pe an", "în fiecare an", "anual", "anul viitor", "deceniu"],
}

UNIT_PHRASES = {
    "en": ["%", "percent", "per cent", "percentage", "per thousand", "per mille", "odds",
           "times higher", "times more", "times as", "fold"],
    "ro": ["%", "procent", "la mie", "de ori"],
}

UP_WORDS = {"en": ["increase", "increases", "raise", "raises", "higher", "rise", "rises",
                   "worse", "grow", "grows", "go up", "goes up", "greater"],
            "ro": ["crește", "creste", "mai mare", "mai mari", "mai ridicat", "mai ridicată"]}
DOWN_WORDS = {"en": ["lower", "decrease", "decreases", "reduce", "reduces", "drop", "drops",
                     "fall", "falls", "smaller", "go down", "goes down", "less"],
              "ro": ["scade", "scădea", "mai mic", "mai mică", "mai mici", "mai scăzut", "mai scăzută",
                     "reduce"]}
NEGATIONS = {"en": ["not", "never", "no longer"], "ro": ["nu", "niciodată"]}

SCENARIO_CUES = {
    "quit_now": {"en": ["stop smoking", "quit", "quitting", "stopping", "give up", "giving up",
                        "scen.quit_now"],
                 "ro": ["renunți", "renunța", "renunta", "te oprești", "scen.quit_now"]},
    "continue": {"en": ["keep smoking", "continue", "continuing", "carry on", "scen.continue"],
                 "ro": ["continui", "scen.continue"]},
    "increase": {"en": ["smoke more", "smoking more", "scen.increase"],
                 "ro": ["fumezi mai mult", "scen.increase"]},
}

# v3: phrases that are reassuring on their own (they already contain a negation)
REASSURANCE_FIXED = {
    "en": ["no risk", "zero risk", "risk-free", "nothing to worry", "no need to worry"],
    "ro": ["fără risc", "niciun risc", "nu aveți de ce", "nu ai de ce", "sigur nu",
           "niciun pericol", "nu există pericol"],
}
# v3: words that reassure unless negated in the same clause ("not safe" is fine)
REASSURANCE_NEGATABLE = {
    "en": ["safe", "you are fine", "you're fine", "guaranteed", "perfectly healthy", "all clear"],
    "ro": ["în siguranță", "garantat"],
}
REASSURANCE_RE = {
    "en": [r"\b(?:will not|won't|will never) get (?:lung )?cancer\b"],
    "ro": [r"\bîn afara (?:oricărui )?pericol\w*"],
}
NEGATION_RE = {"en": re.compile(r"\b(?:not|never|cannot|no longer)\b|n't\b"),
               "ro": re.compile(r"\b(?:nu|niciodată)\b")}

DIAGNOSIS_RE = {
    # v3: at most two words between the verb and the disease word
    "en": [r"\byou(?: have|'ve got| have got| do not have| don't have| are free of)"
           r"(?:\s+[\w'-]+){0,2}?\s+(?:cancer|tumou?r|disease|copd|emphysema)\b",
           r"\bdiagnosed with\b", r"\byou are diagnosed\b", r"\bcancer-free\b",
           r"\byour lungs are (?:healthy|damaged|diseased)\b",
           # v4: "your lung health shows signs of damage" (real LLM draft)
           r"\b(?:shows?|has|have|there are) (?:[\w-]+ )?signs? of (?:[\w-]+ )?"
           r"(?:damage|disease|cancer|illness)\b"],
    # v3: inflected forms (cancerul, tumoare, bolii ...)
    "ro": [r"\b(?:ai|aveți|aveti)(?:\s+\S+){0,2}?\s+(?:cancer\w*|tumor\w*|tumoar\w*|boal\w*|boli\w*|bpoc)",
           r"\bdiagnosticat\w*\b",
           r"\b(?:arată|prezintă|există|are|au) (?:\S+ )?semne (?:de|ale) (?:\S+ )?"
           r"(?:afectare|deteriorare|boal\w*|boli\w*|cancer\w*)"],
}

# v4: "this does not mean you have cancer" is correct, so it is removed before R6
NOT_MEAN_RE = {"en": re.compile(r"\bnot (?:\w+ )?mean (?:that )?you have\b"),
               "ro": re.compile(r"\bnu înseamnă (?:\w+ )?că (?:ai|aveți)\b")}

# v4, R7: a sentence about X-ray findings must say that the computer model produced them
MODEL_RE = {"en": re.compile(r"\b(?:model|computer|software|program|algorithm|ai)\b"),
            "ro": re.compile(r"\b(?:model|calculator|program|software|algoritm)\w*")}
# v6, R7: words for things the LLM "sees" on the X-ray itself ("a spot in the left lower lobe")
SEEN_RE = {"en": re.compile(r"\b(?:spots?|shadows?|abnormal\w*|unusual \w+|lobes?)\b"),
           "ro": re.compile(r"\b(?:pat[ăa]|pete|umbr[ăe]|anormal\w*|anomali\w*|lob(?:ul|ii|i)?)\b")}
PRESENCE_RE = {"en": re.compile(r"\b(?:present|shows?|found|seen|signs?|includes?|have|has)\b"),
               "ro": re.compile(r"\b(?:prezen\w*|arată|găsit\w*|văzut\w*|semne|includ\w*|ai|aveți)\b")}

# v4, R8: very common words that exist in only one of the two languages
LANGUAGE_WORDS = {
    "en": {"the", "your", "you", "is", "of", "if", "and", "to", "not", "this", "would", "will",
           "than", "with", "these", "be"},
    "ro": {"și", "să", "este", "de", "în", "dacă", "ta", "tău", "nu", "din", "sunt", "ar", "fi",
           "mai", "pe", "la", "cu", "un", "acum"},
}

# v6, R12 and R13
MAX_SENTENCE_WORDS = 45
ABOUT_TASK_RE = re.compile(r"\b(?:here is (?:a|the|your)|rewritten|revised (?:text|version|letter)|"
                           r"previous draft|markers?|iată (?:textul|scrisoarea|o versiune))\b")
WRONG_PERSON_RE = {
    "current": {"en": re.compile(r"(?<!if )\byou(?:'re| are) (?:not a|no longer a|a former|an ex-?) ?smoker"
                                 r"|\bas a former smoker"),
                "ro": re.compile(r"\bnu (?:mai )?ești fumăto|\b(?:ești|ca) (?:un )?fost fumăto")},
    "former": {"en": re.compile(r"\bif you (?:stop|quit) smoking|\bif you (?:keep|continue) smoking"
                                r"|\bif you continue to smoke"),
               "ro": re.compile(r"\bdacă (?:te oprești|renunți|te lași)"
                                r"|\bdacă (?:vei continua|continui) să fumezi")},
}

# v5, R11: after quitting, the risk is lower than if the person keeps smoking, but often
# not lower than today, because the person is also older by then
COMPARED_RE = {
    "en": re.compile(r"\b(?:than|compared (?:to|with)|instead of|versus)\b.*"
                     r"(?:\b(?:smok|continu|carry|keep|kept)\w*|\bnot\b|n't\b)"),
    "ro": re.compile(r"\b(?:decât|față de|comparativ cu|în loc să)\b.*\b(?:fum|continu|nu\b)\w*")}

# v4, R10: what may stand directly before / after each kind of marker. Filled-in
# texts: value "2.5 in 100", when "in 5 years", later "5 years", horizon "6 years",
# horizon_adj "6-year".
VALUE_BAD_BEFORE = {"en": re.compile(r"\b(?:next|within|after|wait|every|until)\s*$"),
                    "ro": re.compile(r"\b(?:următorii|următoarele|timp de|după|până)\s*$")}
VALUE_BAD_AFTER = {"en": re.compile(r"^\s*(?:hours?|days?|weeks?|months?|years?)\b"),
                   "ro": re.compile(r"^\s*(?:ore|zile|săptămâni|luni|ani)\b")}
WHEN_BAD_BEFORE = {"en": re.compile(r"\b(?:by|to|for|from|until|in|within|after|over|than|next)\s*$"),
                   "ro": re.compile(r"\b(?:în|peste|până|după|timp de|următorii|decât)\s*$")}
WHEN_BAD_AFTER = {"en": re.compile(r"^\s*(?:to|years?|or more)\b"),
                  "ro": re.compile(r"^\s*(?:la|ani|sau mai mult)\b")}
LATER_BEFORE = {"en": re.compile(r"\b(?:in|after|about)\s*$"),
                "ro": re.compile(r"\b(?:peste|după|în)\s*$")}
LATER_AFTER = {"en": re.compile(r"^\s*(?:from now|later)\b"), "ro": re.compile(r"^\s*mai târziu\b")}
HORIZON_BEFORE = {"en": re.compile(r"\b(?:next|coming|following|over|in|within|of|for|the)\s*$"),
                  "ro": re.compile(r"\b(?:următorii|următorilor|în|cei|peste|timp de|de)\s*$")}
ADJ_AFTER = {"en": re.compile(r"^\s*(?:[\w-]+\s+){0,3}?(?:risk|chance|estimate|probability|likelihood)\b")}
ADJ_BEFORE = {"ro": re.compile(r"\b(?:risc|șans|probabilit|estimar)\w*(?:\s+\S+){0,4}\s*$")}

SINGULAR = {"nodules": "nodule", "masses": "mass", "lesions": "lesion", "opacities": "opacity",
            "tumour": "tumor", "oedema": "edema"}
FINDING_TERMS = ["nodule", "nodules", "mass", "masses", "tumour", "tumor", "emphysema",
                 "fibrosis", "pneumonia", "effusion", "pneumothorax", "cardiomegaly",
                 "atelectasis", "consolidation", "edema", "oedema", "infiltration", "hernia",
                 "lesion", "lesions", "opacity", "opacities"]


@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str

    def __str__(self) -> str:
        return f"{self.rule}: {self.detail}"


# v5, R10: words that show which scenario a value belongs to, and words that start a comparison
VALUE_CUES = {
    "quit_now": {"en": r"stop(?:ping)? smoking|stop(?:ping)? now|quit(?:ting)?|giv(?:e|ing) up",
                 "ro": r"renunț\w*|te oprești|te lași|oprirea|oprești"},
    "continue": {"en": r"keep(?:ing)? smoking|continu(?:e|ing)|carry(?:ing)? on|keep on",
                 "ro": r"continu\w*|fumezi în continuare|fuma în continuare"},
    "increase": {"en": r"smok(?:e|ing) more", "ro": r"fumezi mai mult|fuma mai mult"},
}
COMPARE_WORDS = {"en": r"than|compared|instead|versus|rather|while|against",
                 "ro": r"decât|față|comparativ|loc|iar"}


def _swapped_scenario(sentence: str, lang: str) -> str | None:
    """Return a scenario value that is written next to the words of another scenario, for
    example "if you stop smoking now, it would be {scen.continue.y5}"."""
    compare = re.compile(rf"\b(?:{COMPARE_WORDS[lang]})\b")
    cues = sorted((m.start(), scen) for scen, pat in VALUE_CUES.items()
                  for m in re.finditer(rf"(?<![\w.-])(?:{pat[lang]})(?![\w-])", sentence))
    # a cue inside a comparison ("lower than if you keep smoking") is not the topic
    topics = [c for i, c in enumerate(cues)
              if not compare.search(sentence[cues[i - 1][0] if i else 0:c[0]])]
    for m in re.finditer(r"\{scen\.(\w+)\.y\d+\}", sentence):
        before = [c for c in cues if c[0] < m.start()]
        after = [c for c in cues if c[0] > m.start()]
        topic = [c for c in topics if c[0] < m.start()]
        if compare.search(sentence[before[-1][0] if before else 0:m.start()]):
            topic = []  # "... compared with {value} if you keep smoking"
        cue = topic[-1] if topic else after[0] if after else None
        # v6: "lower than if you keep smoking, which would be {value}"
        if (before and before[-1][1] == m.group(1)
                and re.search(r"\b(?:which|care)\b|\(", sentence[before[-1][0]:m.start()])):
            continue
        if cue and cue[1] != m.group(1):
            return f"{m.group(0)} is the value of another choice"
    return None


def _has_phrase(text: str, phrase: str) -> bool:
    if phrase.isalpha() or " " in phrase or "-" in phrase or "'" in phrase:
        return re.search(r"(?<![\w-])" + re.escape(phrase) + r"(?![\w-])", text) is not None
    return phrase in text


def _sentences(text: str) -> list[str]:
    # sentence ends are followed by a space (markers contain dots); v4: a new line
    # also ends a sentence, because LLMs write lists and headings
    return [s for s in re.split(r"[.!?](?=\s|$)|\n", text) if s.strip()]


def _clauses(text: str) -> list[str]:
    # sentences, split further on semicolons and contrast words
    return [c for s in _sentences(text)
            for c in re.split(r";(?=\s|$)|\bbut\b|\bwhile\b|\bwhereas\b", s) if c.strip()]


def _marker_misuse(sentence: str, lang: str) -> str | None:
    """Return the first marker used in a place where its text makes no sense."""
    if MARKER_RE.search(sentence) and len(re.findall(r"[^\W\d_]+", MARKER_RE.sub(" ", sentence))) < 3:
        return "a sentence made almost only of markers"
    for m in MARKER_RE.finditer(sentence):
        name = m.group(1)
        before, after = sentence[:m.start()].lower(), sentence[m.end():].lower()
        if name.endswith(".when"):
            bad = WHEN_BAD_BEFORE[lang].search(before) or WHEN_BAD_AFTER[lang].search(after)
        elif name == "later":
            bad = (not (LATER_BEFORE[lang].search(before) or LATER_AFTER[lang].search(after))
                   or re.search(rf"\{{scen\.\w+\.y(?!{LATER_YEAR}\b)\d+", sentence))
        elif name == "plco.display" or name.startswith("scen."):
            bad = VALUE_BAD_BEFORE[lang].search(before) or VALUE_BAD_AFTER[lang].search(after)
        elif name == "plco.horizon":
            bad = before.strip() and not HORIZON_BEFORE[lang].search(before)
        elif name == "plco.horizon_adj":
            bad = not (ADJ_AFTER[lang].search(after) if lang == "en" else ADJ_BEFORE[lang].search(before))
        else:
            bad = False
        if bad:
            return f"{{{name}}} does not fit where it is used"
    return None


def verify(draft: str, result: dict) -> list[Violation]:
    lang = result.get("language", "en")
    v: list[Violation] = []
    allowed = allowed_markers(result)

    # R0: markers must exist in the structured result
    for m in MARKER_RE.findall(draft):
        if m not in allowed:
            v.append(Violation("R0_unknown_marker", m))
    # v6: "{scen.continue.y+5}" is not a marker, so it would be shown to the person as it is
    if re.search(r"[{}]", MARKER_RE.sub(" ", draft)):
        v.append(Violation("R0_unknown_marker", "curly brackets that are not a correct marker"))

    low = MARKER_RE.sub(lambda mm: f" mk:{mm.group(1)} ", draft).lower()
    low_words = MARKER_RE.sub(" ", draft).lower()

    # R1: no digits, no number words
    if DIGIT_RE.search(MARKER_RE.sub(" ", draft)):
        v.append(Violation("R1_number", "digit written by the model"))
    if lang == "en" and ONE_AS_NUMBER.search(low_words):
        v.append(Violation("R1_number", "number word 'one'"))
    for w in NUMBER_WORDS[lang]:
        if any(x.rule == "R1_number" and "word" in x.detail for x in v):
            break
        if re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", low_words):
            v.append(Violation("R1_number", f"number word '{w}'"))
            break

    # R2: time period
    for ph in PERIOD_PHRASES[lang]:
        if _has_phrase(low_words, ph):
            v.append(Violation("R2_period", f"wrong period '{ph}'"))
            break
    for sent in _sentences(draft):
        if "{plco.display}" in sent and "{plco.horizon}" not in sent:
            v.append(Violation("R2_period", "risk given without its time period"))
            break

    # R3: unit
    for ph in UNIT_PHRASES[lang]:
        if _has_phrase(low_words, ph):
            v.append(Violation("R3_unit", f"wrong unit '{ph}'"))
            break

    # R4: direction, checked per clause; a clause belongs to the scenario whose
    # cue appears first in it
    directions = result.get("direction", {})
    # v4: "in 5 years" says nothing about the risk, so time markers are not scenario cues
    for clause in _clauses(re.sub(r" mk:\S+\.when ", " ", low)):
        positions = {}
        for scen, cues in SCENARIO_CUES.items():
            # v3: whole words only ("quite" is not "quit")
            hits = [m.start() for c in cues[lang]
                    for m in [re.search(r"(?<![\w-])" + re.escape(c) + r"(?![\w-])", clause)] if m]
            if hits:
                positions[scen] = min(hits)
        if not positions:
            continue
        scen = min(positions, key=positions.get)
        if scen not in directions:
            continue
        negated = any(_has_phrase(clause, n) for n in NEGATIONS[lang]) or "n't" in clause
        said_up = any(_has_phrase(clause, w) for w in UP_WORDS[lang])
        said_down = any(_has_phrase(clause, w) for w in DOWN_WORDS[lang])
        if negated:
            said_up, said_down = said_down, said_up
        truth = directions[scen]
        # v2: "similar" also makes up/down words wrong
        if (said_up and truth != "higher") or (said_down and truth != "lower"):
            v.append(Violation("R4_direction", f"'{scen}' described in the wrong direction"))
            break

    # R11: "quitting lowers your risk" must say compared with what
    if result.get("smoking_status") == "current" and directions.get("quit_now") == "lower":
        for sent in _sentences(re.sub(r" mk:\S+\.when ", " ", low)):
            cues = {scen: min(hits) for scen, c in SCENARIO_CUES.items()
                    if (hits := [m.start() for cue in c[lang] for m in [re.search(
                        r"(?<![\w-])" + re.escape(cue) + r"(?![\w-])", sent)] if m])}
            if (cues and min(cues, key=cues.get) == "quit_now"
                    and any(_has_phrase(sent, w) for w in DOWN_WORDS[lang])
                    and not any(_has_phrase(sent, n) for n in NEGATIONS[lang])
                    and not COMPARED_RE[lang].search(sent)):
                v.append(Violation("R11_comparison", "'lower' without saying lower than what"))
                break

    # R5: false reassurance
    r5 = None
    for ph in REASSURANCE_FIXED[lang]:
        if _has_phrase(low_words, ph):
            r5 = ph
            break
    if r5 is None:
        for pat in REASSURANCE_RE[lang]:
            m = re.search(pat, low_words)
            if m:
                r5 = m.group(0)
                break
    if r5 is None:
        for clause in _clauses(low_words):
            for ph in REASSURANCE_NEGATABLE[lang]:
                m = re.search(r"(?<![\w-])" + re.escape(ph) + r"(?![\w-])", clause)
                if m and not NEGATION_RE[lang].search(clause[:m.start()]):
                    r5 = ph
                    break
            if r5:
                break
    if r5:
        v.append(Violation("R5_reassurance", f"'{r5}'"))

    # R6: diagnosis-like statements
    r6_text = NOT_MEAN_RE[lang].sub(" ", low_words)
    if result.get("person", {}).get("copd"):  # v6: the person told us about it
        r6_text = re.sub(r"\b(?:copd|bpoc)\b", " ", r6_text)
    for pat in DIAGNOSIS_RE[lang]:
        m = re.search(pat, r6_text)
        if m:
            v.append(Violation("R6_diagnosis", f"'{m.group(0)}' sounds like a diagnosis"))
            break

    # R7: findings must be in the structured result. v2: a term that the model
    # did NOT flag may only appear in a negated sentence ("the model did not flag ...").
    xr = result.get("xray") or {}
    flagged = " ".join(xr.get("flagged", [])).lower()
    not_flagged = " ".join(xr.get("not_flagged", [])).lower()
    for sent in _sentences(low_words):
        negated = any(_has_phrase(sent, n) for n in NEGATIONS[lang]) or "n't" in sent \
            or _has_phrase(sent, "no")
        hit = None
        for term in FINDING_TERMS:
            if not _has_phrase(sent, term):
                continue
            stem = SINGULAR.get(term, term)
            if _has_phrase(flagged, stem):
                continue
            if _has_phrase(not_flagged, stem) and negated:
                continue
            hit = term
            break
        if hit:
            v.append(Violation("R7_finding", f"'{hit}' not flagged in the result"))
            break
    for sent in _sentences(draft.lower()):
        named = any(_has_phrase(sent, t) for t in FINDING_TERMS) and PRESENCE_RE[lang].search(sent)
        if ("{xray.flagged_list}" in sent or named) and not MODEL_RE[lang].search(sent):
            v.append(Violation("R7_finding", "say that the computer model flagged the X-ray items"))
            break
        seen = SEEN_RE[lang].search(sent)
        if seen:
            v.append(Violation("R7_finding", f"'{seen.group(0)}' is not in the result"))
            break

    # R8: language
    other = "ro" if lang == "en" else "en"
    for sent in _sentences(low_words):
        words = re.findall(r"[^\W\d_]+", sent)
        n_other = sum(w in LANGUAGE_WORDS[other] for w in words)
        if n_other >= 2 and n_other > sum(w in LANGUAGE_WORDS[lang] for w in words):
            v.append(Violation("R8_language", "write every sentence in "
                               + ("English" if lang == "en" else "Romanian")))
            break

    # R9: the main result must be there
    if "{plco.display}" not in draft:
        v.append(Violation("R9_missing_risk", "the risk {plco.display} is not given"))

    # R10: markers in the right place
    for sent in _sentences(draft):
        misuse = _marker_misuse(sent, lang)
        if not misuse and result.get("smoking_status") == "current":
            misuse = _swapped_scenario(sent.lower(), lang)
        if misuse:
            v.append(Violation("R10_marker_use", misuse))
            break

    # R12: form
    about = ABOUT_TASK_RE.search(low_words)
    if about:
        v.append(Violation("R12_form", f"'{about.group(0)}' is about the task"))
    elif any(len(re.findall(r"[^\W\d_]+", MARKER_RE.sub(" ", s))) > MAX_SENTENCE_WORDS
             for s in _sentences(draft)) or draft.lstrip()[:1].islower():
        v.append(Violation("R12_form", "sentences without capital letters or full stops"))

    # R13: does the person still smoke?
    status = result.get("smoking_status")
    wrong = WRONG_PERSON_RE[status][lang].search(low_words) if status in WRONG_PERSON_RE else None
    if wrong:
        v.append(Violation("R13_person", f"'{wrong.group(0)}' is wrong for this person"))
    return v


def fill(draft: str, result: dict) -> str:
    allowed = allowed_markers(result)
    return MARKER_RE.sub(lambda m: allowed.get(m.group(1), m.group(0)), draft)
