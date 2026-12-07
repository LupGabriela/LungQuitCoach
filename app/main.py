"""FastAPI application (research prototype, not a medical device)."""
from __future__ import annotations

import io
import os
import time

from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from .explain.llm_client import OllamaLLM
from .explain.pipeline import explain
from .imaging import xray
from .result import build_result
from .schemas import ExplainRequest, Questionnaire, XrayInfo
from .visual.lung_stage import build_visual

AI_NOTICE = ("This explanation was written by an AI system from your numbers and checked "
             "automatically. It is not a diagnosis.")

app = FastAPI(title="Lung Health & Quit Coach (research prototype)", version="0.2.0")

VIEWER_DIR = Path(__file__).parent / "static" / "viewer"
# 3D lung illustration viewer (plain HTML + three.js, served from the same origin)
app.mount("/viewer", StaticFiles(directory=VIEWER_DIR, html=True), name="viewer")


def _llm():
    """Use a local Ollama model only if LLM_BACKEND=ollama; otherwise template only."""
    if os.environ.get("LLM_BACKEND") == "ollama":
        return OllamaLLM(model=os.environ.get("OLLAMA_MODEL", "qwen3:4b"))
    return None


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "xray_available": xray.available(),
            "llm_backend": os.environ.get("LLM_BACKEND", "template")}


@app.post("/risk")
def risk(q: Questionnaire) -> dict:
    return build_result(q)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/viewer/")


@app.post("/visual")
def visual(q: Questionnaire) -> dict:
    """Stages for the 3D lung ILLUSTRATION (not a prediction), one per year 0-7.
    Uses only the smoking history and the optional lung-function test; the risk
    number and the X-ray are not used (thesis plan 8.5.2)."""
    return build_visual(q, years=tuple(range(0, 8)))


@app.post("/explain")
def explain_endpoint(req: ExplainRequest) -> dict:
    t0 = time.perf_counter()
    result = build_result(req.questionnaire, req.xray)
    exp = explain(result, _llm())
    body = {"result": result, "explanation": exp.model_dump(),
            "notice": "Research prototype. Illustration and estimates only, not a diagnosis.",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}
    # AI Act Art. 50: tell the reader when a text was written by an AI system
    if exp.source == "llm":
        body["ai_notice"] = AI_NOTICE
    return body


@app.post("/xray")
def xray_endpoint(file: UploadFile = File(...)) -> dict:
    # plain def on purpose: FastAPI runs it in a threadpool, so the CPU-heavy
    # model call does not block other requests
    if not xray.available():
        raise HTTPException(status_code=503, detail="TorchXRayVision is not installed")
    from PIL import Image
    import numpy as np
    data = file.file.read()
    try:
        img = np.array(Image.open(io.BytesIO(data)).convert("L"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="not a readable image") from exc
    sc = xray.scores(img)
    yes, no = xray.flagged(sc)
    return {"scores": sc, "xray": XrayInfo(provided=True, flagged=yes, not_flagged=no).model_dump(),
            "note": "Scores, not probabilities. Not a diagnosis."}
