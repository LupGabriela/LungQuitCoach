"""Real local LLMs through the whole flow: risk -> X-ray scores -> LLM draft -> verifier -> text.

Runs FICTIONAL cases in English and Romanian through the same pipeline as the API and
saves every raw draft, also the rejected ones, with the rules it broke and the time.
Case 1 is fixed and uses real X-ray scores; the others come from experiments/cases.py, half of
them former smokers and half with X-ray items, and every case gives the LLM a different prompt.

Run: python -m experiments.happy_flow                             1 case
     python -m experiments.happy_flow --cases 10                  about 40-70 minutes
     python -m experiments.happy_flow --image path/to/xray.png    run the X-ray model for case 1
"like template" is how similar a finished text is to the fixed template (1.0 = the same words).
Without --image, the scores recorded in experiment E4 for 00000001_000.png are used.
Writes experiments/results/happy_flow_<date>_<time>.json after every text, so a run that is
stopped early keeps its results.
"""
from __future__ import annotations

import argparse
import csv
import difflib
import json
import os
import platform
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from statistics import median

from app.explain.llm_client import DEFAULT_MODEL, OllamaLLM
from app.explain.pipeline import build_prompt, explain
from app.explain.template import template_draft
from app.explain.verifier import fill, verify
from app.imaging import xray
from app.result import build_result
from app.schemas import Questionnaire, XrayInfo
from experiments.cases import make_cases

OUT = Path(__file__).parent / "results"
E4_IMAGE = "00000001_000.png"
HOST = os.environ.get("OLLAMA_HOST_URL", "http://localhost:11434")
SEED = 2027  # new cases: prompt and verifier were changed after seeing the cases of 2026
CASE = dict(age=62, education=3, bmi=27, smoking_status="current", cigs_per_day=20,
            smoking_years=40)


class RecordingLLM:
    """Passes calls to the real model and keeps each draft and its time."""

    def __init__(self, llm: OllamaLLM):
        self.llm = llm
        self.calls: list[dict] = []

    def generate(self, prompt: str) -> str:
        t0 = time.perf_counter()
        call: dict = {"prompt": prompt, "draft": None, "error": None}
        self.calls.append(call)
        try:
            call["draft"] = self.llm.generate(prompt)
            return call["draft"]
        except Exception as exc:
            call["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            call["seconds"] = round(time.perf_counter() - t0, 2)


def ollama_get(path: str) -> dict:
    with urllib.request.urlopen(HOST + path, timeout=10) as r:
        return json.loads(r.read())


def xray_scores(image: str | None) -> tuple[dict[str, float], str]:
    if image:
        import numpy as np
        from PIL import Image
        return xray.scores(np.array(Image.open(image).convert("L"))), f"live model run on {image}"
    with open(OUT / "e4_scores.csv", encoding="utf-8") as f:
        sc = {r["pathology"]: float(r["score"]) for r in csv.DictReader(f)
              if r["image"] == E4_IMAGE and r["degradation"] == "original"}
    return sc, f"recorded E4 scores for {E4_IMAGE} (the X-ray model was not run now)"


def pick_cases(first: tuple, n: int) -> list[tuple]:
    """The first generated cases that fill the four groups evenly with distinct prompts."""
    groups = [("current", True), ("former", True), ("current", False), ("former", False)]
    cases, pool = [first], make_cases(2000, SEED)
    prompts = {build_prompt(build_result(*first))}
    while len(cases) < n:
        status, xray_items = groups[len(cases) % 4]
        case = next(c for c in pool if c[0].smoking_status == status and bool(c[1].flagged) == xray_items
                    and build_prompt(build_result(*c)) not in prompts)
        prompts.add(build_prompt(build_result(*case)))
        cases.append(case)
    return cases


def like_template(text: str, result: dict) -> float:
    template = fill(template_draft(result), result)
    return round(difflib.SequenceMatcher(None, template.split(), text.split(),
                                         autojunk=False).ratio(), 2)


def summarise(runs: list[dict]) -> list[dict]:
    rows = []
    for model, lang in dict.fromkeys((r["model"], r["language"]) for r in runs):
        sub = [r for r in runs if (r["model"], r["language"]) == (model, lang)]
        llm = [r for r in sub if r["source"] == "llm"]
        rules = Counter(v.split(":")[0] for r in sub for c in r["calls"] for v in c["violations"] or [])
        rows.append({
            "model": model, "language": lang, "texts": len(sub),
            "accepted_first_try": sum(r["attempts"] == 1 for r in llm),
            "accepted_after_retry": sum(r["attempts"] == 2 for r in llm),
            "template_used": len(sub) - len(llm),
            "like_template_median": median(r["like_template"] for r in llm) if llm else None,
            "seconds_per_text_median": round(median(sum(c["seconds"] for c in r["calls"])
                                                    for r in sub), 1),
            "broken_rules": dict(rules.most_common())})
    return rows


def main(models: list[str], image: str | None, n_cases: int) -> int:
    try:
        version = ollama_get("/api/version")["version"]
        installed = {m["name"]: m for m in ollama_get("/api/tags")["models"]}
    except (urllib.error.URLError, OSError) as exc:
        print(f"Cannot reach Ollama at {HOST} ({exc}). Open the Ollama app, then run this again.")
        return 1
    names = [m if ":" in m else m + ":latest" for m in models]
    missing = [m for m in names if m not in installed]
    if missing:
        print("Not installed: " + ", ".join(missing))
        print("Installed: " + (", ".join(installed) or "none"))
        print("Install with: ollama pull " + missing[0])
        return 1

    scores, source = xray_scores(image)
    flagged, not_flagged = xray.flagged(scores)
    print(f"Ollama {version} | X-ray of case 1: {source}")
    cases = pick_cases((Questionnaire(**CASE), XrayInfo(provided=True, flagged=flagged,
                                                        not_flagged=not_flagged)), n_cases)

    OUT.mkdir(exist_ok=True)
    path = OUT / f"happy_flow_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
    report = {
        "ollama_version": version, "python": platform.python_version(),
        "system": platform.platform(),
        "models": {n: {"digest": installed[n].get("digest"),
                       "details": installed[n].get("details")} for n in names},
        "n_cases": n_cases, "cases_seed": SEED,
        "xray_source_case_1": source, "xray_scores_case_1": scores, "summary": [], "runs": []}
    runs, total = report["runs"], len(names) * len(cases) * 2
    for name in names:  # one model at a time, so Ollama loads each model only once
        for i, (q, xr) in enumerate(cases, 1):
            for lang in ("en", "ro"):
                result = build_result(q.model_copy(update={"language": lang}), xr)
                llm = RecordingLLM(OllamaLLM(model=name, host=HOST))
                exp = explain(result, llm)
                for c in llm.calls:
                    c["violations"] = ([str(v) for v in verify(c["draft"], result)]
                                       if c["draft"] is not None else None)
                run = {"case": i, "model": name, "language": lang, "source": exp.source,
                       "attempts": exp.attempts, "like_template": like_template(exp.text, result),
                       "final_text": exp.text, "calls": llm.calls,
                       "questionnaire": q.model_dump(), "flagged": xr.flagged}
                runs.append(run)
                report["summary"] = summarise(runs)
                path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"\n=== {len(runs)}/{total} {name} [{lang}] case {i} -> {exp.source}, "
                      f"like template {run['like_template']}")
                for k, c in enumerate(llm.calls, 1):
                    print(f"  try {k} ({c['seconds']} s): {c['error'] or c['violations'] or 'accepted'}")
                print("  " + exp.text)

    print("\nSUMMARY")
    for r in report["summary"]:
        print(f"  {r['model']} [{r['language']}]: {r['accepted_first_try']} accepted at once, "
              f"{r['accepted_after_retry']} after a retry, {r['template_used']} used the template "
              f"(of {r['texts']}); like template {r['like_template_median']}; "
              f"{r['seconds_per_text_median']} s per text")
    print(f"\nSaved: {path}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # Romanian letters in the Windows console
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=[DEFAULT_MODEL, "qwen3:8b"])
    ap.add_argument("--image", help="chest X-ray file; needs requirements-xray.txt")
    ap.add_argument("--cases", type=int, default=1)
    a = ap.parse_args()
    sys.exit(main(a.models, a.image, max(1, a.cases)))
