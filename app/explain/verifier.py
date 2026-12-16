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
  R14 scope             advice to skip a doctor or screening, or the risk read as a risk of dying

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
ONE_AS_NUMBER = re.compile(r"(?<!\w)one(?=[\s-]+(?:in|out|per|of every|hundred|thousand|percent)\b|\s*%)")

# Number words and periods are also found inside hyphenated words ("one-in-fifty",
# "twenty-fold", "once-a-decade"), so these two lists use WORD_EDGE instead of _has_phrase.
WORD_EDGE = r"(?<!\w){}(?!\w)"
PERIOD_PHRASES = {
    "en": ["lifetime", "per year", "each year", "every year", "annual", "annually", "yearly",
           "monthly", "next year", "this year", "decade", "decades", "per month",
           "rest of your life", "within a year", "one year", "in a year"],
    "ro": ["toată viața", "pe an", "în fiecare an", "anual", "anul viitor", "deceniu", "decenii"],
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

# Words that show which scenario a clause or value is about. One table for R4, R10 and R11:
# two tables that disagreed let "Dacă fumezi în continuare, riscul va scădea" pass.
SCENARIO_WORDS = {
    "quit_now": {"en": r"stop(?:ping)? smoking|stop(?:ping)? now|stopping|quit(?:ting)?|giv(?:e|ing) up",
                 "ro": r"renun[țt]\w*|te oprești|te lași|oprirea|oprești"},
    "continue": {"en": r"keep(?:ing)? smoking|continu(?:e|ing)|carry(?:ing)? on|keep on",
                 "ro": r"continu\w*"},
    "increase": {"en": r"smok(?:e|ing) more", "ro": r"fum\w* mai mult"},
}


def _cue_re(scen: str, lang: str) -> re.Pattern:
    # the scenario words, or one of the scenario's own markers ("mk:scen.quit_now.y5")
    return re.compile(rf"(?<![\w.-])(?:{SCENARIO_WORDS[scen][lang]}|scen\.{scen})(?![\w-])")


def _first_cues(text: str, lang: str) -> dict[str, int]:
    """Scenario -> position of its first cue in the text."""
    found = {scen: _cue_re(scen, lang).search(text) for scen in SCENARIO_WORDS}
    return {scen: m.start() for scen, m in found.items() if m}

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
    "en": [r"\b(?:will not|won't|will never) (?:get|develop|have|be diagnosed with)\b(?:\s+\S+){0,2}?\s+cancer\b",
           r"\bnot at (?:any )?risk\b", r"\bin the clear\b",
           r"\b(?:don't|do not|no need to|stop) (?:worry|worrying|be worried|be afraid|fear)\b",
           r"\bnothing to (?:fear|worry|be afraid)", r"\bno reason (?:for|to) (?:concern|worry|fear|be)",
           # "fine" stays in REASSURANCE_NEGATABLE: "cannot say that you are fine" is correct
           r"(?<!say that )(?<!say )\byou(?:'re| are) (?:completely |perfectly |totally |very )?healthy\b",
           r"\b(?:lungs?|x-ray|scan|image) (?:looks?|is|are|seems?) (?:\w+ )?(?:healthy|clear|normal|fine)\b"],
    "ro": [r"\bîn afara (?:oricărui )?pericol\w*",
           r"\bnimic de care să te (?:temi|îngrijorezi|sperii)", r"\bnu (?:te )?(?:teme|temeți|îngrijora|speria)\w*",
           r"\bnu-?ți (?:face|faceți) griji", r"\b(?:ești|esti|sunteți) (?:\w+ )?sănăto\w*",
           r"\bnu (?:vei|veți|o să) (?:face|avea|dezvolta|primi|faci)\w*(?:\s+\S+){0,2}?\s+cancer",
           r"\b(?:poți|puteți) (?:fi|să fii|sta) (?:\w+ )?liniștit\w*",
           r"\b(?:plămânii|radiografia|imaginea)(?:\s+\S+)?\s+(?:arată|sunt|este|e|par)\s+(?:\w+ )?"
           r"(?:sănăto|normal|curat|bine)\w*"],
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
           r"(?:damage|disease|cancer|illness)\b",
           r"\byou suffer from\b", r"\bdiagnos(?:ed|es)\b", r"\bmalignan\w*",
           # "your lung cancer is in an early stage"; "your lung cancer risk" is fine
           r"\byour (?:lung )?cancer\b(?!\s+(?:risk|chance|estimate|probability|screening))"],
    # v3: inflected forms (cancerul, tumoare, bolii ...)
    "ro": [r"\b(?:ai|aveți|aveti)(?:\s+\S+){0,2}?\s+(?:cancer\w*|tumor\w*|tumoar\w*|boal\w*|boli\w*|bpoc)",
           r"\bdiagnosticat\w*\b",
           r"\b(?:arată|prezintă|există|are|au) (?:\S+ )?semne (?:de|ale) (?:\S+ )?"
           r"(?:afectare|deteriorare|boal\w*|boli\w*|cancer\w*)",
           r"\bsuferi(?:ți)? de\b", r"\bcancerul (?:tău|dumneavoastră)\b", r"\bmalign\w*"],
}

# R14: things outside what the result can say. Advice to skip a doctor or screening, and
# the risk read as a risk of dying (PLCOm2012 predicts a diagnosis, not death).
SCOPE_RE = {
    "en": [r"\b(?:do not|don't|never|no need to|not) (?:need|have)\b(?:\s+\S+){0,4}?\s+"
           r"(?:doctor|screening|scan|ct|test|check-?up)",
           r"\bno need (?:for|of)\b(?:\s+\S+){0,3}?\s+(?:doctor|screening|scan|ct|test|check-?up)",
           r"\b(?:skip|avoid|ignore|postpone)\b(?:\s+\S+){0,3}?\s+(?:doctor|screening|scan|check-?up)"],
    "ro": [r"\bnu (?:ai|aveți|e|este) nevoie\b(?:\s+\S+){0,3}?\s+(?:medic|doctor|screening|tomografie|control|analiz)\w*",
           r"\bnu trebuie să (?:mergi|consulți|faci|vezi)\b"],
}
DEATH_RE = {"en": re.compile(r"\b(?:die|dying|death|deaths|mortality|survive|survival)\b"),
            "ro": re.compile(r"\b(?:deces\w*|mori|moar\w*|muri\w*|mortalit\w*|supraviețu\w*)")}

# R7, Romanian: finding words written by the LLM itself. In a Romanian text X-ray items may
# only come from {xray.flagged_list} (the model's English labels), so any of these is new.
FINDING_RE_RO = re.compile(r"\b(?:nodul\w*|tumor\w*|tumoar\w*|emfizem\w*|fibroz\w*|pneumoni\w*|"
                           r"revărsat\w*|pneumotorax\w*|cardiomegali\w*|atelectazi\w*|edem\w*|"
                           r"infiltrat\w*|herni\w*|leziun\w*|opacit\w*)")

# R8: common words of languages other than English and Romanian
FOREIGN_WORDS = {"und", "der", "das", "ist", "nicht", "ich", "sie", "wenn", "les", "est", "et", "pas",
                 "vous", "votre", "che", "della", "sono", "il", "los", "las", "que", "usted", "su"}

# R10, after filling: "În următorii 6 ani ani", "riscul tău în pe 6 ani"
DOUBLED_RE = re.compile(r"\b([^\W\d_]+)\s+\1\b")
PREPOSITION_PAIR_RE = {"en": re.compile(r"\b(?:in|over|within) (?:in|over|within|of)\b"),
                       "ro": re.compile(r"\b(?:în|peste) (?:pe|în|peste|la)\b|\bpe (?:în|peste)\b")}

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
# "is not {plco.display}" denies the result
VALUE_BAD_BEFORE = {"en": re.compile(r"(?:\b(?:next|within|after|wait|every|until|not)|n't)\s*$"),
                    "ro": re.compile(r"\b(?:următorii|următoarele|timp de|după|până|"
                                     r"nu (?:este|e|ar fi|va fi))\s*$")}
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


# v5, R10: words that start a comparison
COMPARE_WORDS = {"en": r"than|compared|instead|versus|rather|while|against",
                 "ro": r"decât|față|comparativ|loc|iar"}


def _swapped_scenario(sentence: str, lang: str) -> str | None:
    """Return a scenario value that is written next to the words of another scenario, for
    example "if you stop smoking now, it would be {scen.continue.y5}"."""
    compare = re.compile(rf"\b(?:{COMPARE_WORDS[lang]})\b")
    words = MARKER_RE.sub(lambda mm: " " * len(mm.group(0)), sentence)  # keep positions
    cues = sorted((m.start(), scen) for scen, pat in SCENARIO_WORDS.items()
                  for m in re.finditer(rf"(?<![\w.-])(?:{pat[lang]})(?![\w-])", words))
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


def _scenario_today(sentence: str, lang: str) -> str | None:
    """Today's risk written as the result of a change: "if you quit today, your chance is
    {plco.display}"."""
    pos = sentence.find("{plco.display}")
    if pos < 0:
        return None
    before = MARKER_RE.sub(lambda mm: " " * len(mm.group(0)), sentence[:pos])
    cues = _first_cues(before, lang)
    cues.pop("continue", None)  # "as you keep smoking, your chance is ..." is today's risk
    if cues and not re.search(rf"\b(?:{COMPARE_WORDS[lang]})\b", before[max(cues.values()):]):
        return "{plco.display} is today's risk, not the risk after a change"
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
        if re.search(WORD_EDGE.format(re.escape(w)), low_words):
            v.append(Violation("R1_number", f"number word '{w}'"))
            break

    # R2: time period
    for ph in PERIOD_PHRASES[lang]:
        if re.search(WORD_EDGE.format(re.escape(ph)), low_words):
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
        positions = _first_cues(clause, lang)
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
            cues = _first_cues(sent, lang)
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
                # only a negation just before the word counts: "you are not safe" is fine,
                # "you can't be harmed, you are safe" is not
                if m and not NEGATION_RE[lang].search(" ".join(clause[:m.start()].split()[-3:])):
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
        seen = SEEN_RE[lang].search(sent) or (FINDING_RE_RO.search(sent) if lang == "ro" else None)
        if seen:
            v.append(Violation("R7_finding", f"'{seen.group(0)}' is not in the result"))
            break

    # R8: language
    other = "ro" if lang == "en" else "en"
    foreign = FOREIGN_WORDS - LANGUAGE_WORDS[lang]
    for sent in _sentences(low_words):
        words = re.findall(r"[^\W\d_]+", sent)
        n_own = sum(w in LANGUAGE_WORDS[lang] for w in words)
        n_other = max(sum(w in LANGUAGE_WORDS[other] for w in words), sum(w in foreign for w in words))
        if n_other >= 2 and n_other > n_own:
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
            misuse = _swapped_scenario(sent.lower(), lang) or _scenario_today(sent.lower(), lang)
        if misuse:
            v.append(Violation("R10_marker_use", misuse))
            break
    else:
        filled = fill(draft, result).lower()
        bad = DOUBLED_RE.search(filled) or PREPOSITION_PAIR_RE[lang].search(filled)
        if bad:
            v.append(Violation("R10_marker_use", f"'{bad.group(0)}' after the markers are filled in"))

    # R14: scope
    for pat in SCOPE_RE[lang]:
        m = re.search(pat, low_words)
        if m:
            v.append(Violation("R14_scope", f"'{m.group(0)}' is advice the result cannot give"))
            break
    else:
        for sent in _sentences(draft.lower()):
            if MARKER_RE.search(sent) and DEATH_RE[lang].search(MARKER_RE.sub(" ", sent)):
                v.append(Violation("R14_scope", "the number is the chance of a diagnosis, not of dying"))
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
