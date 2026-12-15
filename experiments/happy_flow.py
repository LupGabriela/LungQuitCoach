"""Happy flow with a real local LLM: risk -> X-ray scores -> LLM draft -> verifier -> text.

Runs one FICTIONAL case in English and Romanian through the same pipeline as the API
and saves every raw draft, also the rejected ones, with the rules it broke and the time.

Run: python -m experiments.happy_flow
     python -m experiments.happy_flow --image path/to/xray.png
"copied" is how much of a draft matches the example in the prompt (1.0 = word for word).
Without --image, the scores recorded in experiment E4 for 00000001_000.png are used.
Writes experiments/results/happy_flow_<date>_<time>.json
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
from pathlib import Path

from app.explain.llm_client import DEFAULT_MODEL, OllamaLLM
from app.explain.pipeline import example, explain
from app.explain.verifier import verify
from app.imaging import xray
from app.result import build_result
from app.schemas import Questionnaire, XrayInfo

OUT = Path(__file__).parent / "results"
E4_IMAGE = "00000001_000.png"
HOST = os.environ.get("OLLAMA_HOST_URL", "http://localhost:11434")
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


def main(models: list[str], image: str | None) -> int:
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
    xr = XrayInfo(provided=True, flagged=flagged, not_flagged=not_flagged)
    print(f"Ollama {version} | X-ray: {source}\nFlagged: {', '.join(flagged) or 'nothing'}")

    runs = []
    for name in names:
        for lang in ("en", "ro"):
            result = build_result(Questionnaire(**CASE, language=lang), xr)
            llm = RecordingLLM(OllamaLLM(model=name, host=HOST))
            exp = explain(result, llm)
            for c in llm.calls:
                c["violations"] = ([str(v) for v in verify(c["draft"], result)]
                                   if c["draft"] is not None else None)
                c["copied"] = (round(difflib.SequenceMatcher(
                    None, example(result).split(), c["draft"].split(), autojunk=False).ratio(), 2)
                    if c["draft"] is not None else None)
            runs.append({"model": name, "language": lang, "source": exp.source,
                         "attempts": exp.attempts, "final_text": exp.text, "calls": llm.calls})
            print(f"\n=== {name} [{lang}] -> {exp.source}, attempts: {exp.attempts}")
            for i, c in enumerate(llm.calls, 1):
                print(f"  try {i} ({c['seconds']} s, copied {c['copied']}): {c['error'] or c['violations'] or 'accepted'}")
            print("  " + exp.text)

    OUT.mkdir(exist_ok=True)
    path = OUT / f"happy_flow_{time.strftime('%Y-%m-%d_%H%M%S')}.json"
    path.write_text(json.dumps({
        "ollama_version": version, "python": platform.python_version(),
        "system": platform.platform(),
        "models": {n: {"digest": installed[n].get("digest"),
                       "details": installed[n].get("details")} for n in names},
        "case": CASE, "xray_source": source, "xray_scores": scores, "flagged": flagged,
        "runs": runs}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved: {path}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # Romanian letters in the Windows console
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["llama3.2", DEFAULT_MODEL])
    ap.add_argument("--image", help="chest X-ray file; needs requirements-xray.txt")
    a = ap.parse_args()
    sys.exit(main(a.models, a.image))
