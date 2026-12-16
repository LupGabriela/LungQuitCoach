"""FastAPI application (research prototype, not a medical device)."""
from __future__ import annotations

import io
import os
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .explain.llm_client import DEFAULT_MODEL, OllamaLLM
from .explain.pipeline import explain
from .imaging import xray
from .result import build_result
from .schemas import ExplainRequest, Questionnaire, XrayInfo
from .visual.lung_stage import build_visual

# /xray limits (design choices): a 16-bit 3000x3000 PNG is about 18 MB. Behind a reverse proxy,
# also limit the request body there, because the upload is stored before this code runs.
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 50_000_000

AI_NOTICE = ("This explanation was written by an AI system from your numbers and checked "
             "automatically. It is not a diagnosis.")

app = FastAPI(title="Lung Health & Quit Coach (research prototype)", version="0.2.0")


@app.exception_handler(RequestValidationError)
def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default reply echoes the input back, which fails for NaN and repeats
    # personal data; send only where and why the input was rejected
    errors = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})

VIEWER_DIR = Path(__file__).parent / "static" / "viewer"
# 3D lung illustration viewer (plain HTML + three.js, served from the same origin)
app.mount("/viewer", StaticFiles(directory=VIEWER_DIR, html=True), name="viewer")


def _llm():
    """Use a local Ollama model only if LLM_BACKEND=ollama; otherwise template only."""
    if os.environ.get("LLM_BACKEND") == "ollama":
        return OllamaLLM(model=os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL))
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
    number and the X-ray are not used."""
    return build_visual(q, years=tuple(range(8)))


@app.post("/explain")
def explain_endpoint(req: ExplainRequest) -> dict:
    t0 = time.perf_counter()
    result = build_result(req.questionnaire, req.xray)
    exp = explain(result, _llm())
    body = {"result": result, "explanation": exp.model_dump(),
            "notice": "Research prototype. Illustration and estimates only, not a diagnosis.",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}
    # EU AI Act Art. 50: tell the reader when a text was written by an AI system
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
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="image larger than 25 MB")
    try:
        im = Image.open(io.BytesIO(data))  # reads only the header
        if im.format not in ("PNG", "JPEG"):
            raise HTTPException(status_code=415, detail="only PNG or JPEG images")
        if im.width * im.height > MAX_PIXELS:  # decompression bomb guard, before decoding
            raise HTTPException(status_code=413, detail="image has too many pixels")
        img = np.array(im.convert("L"))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="not a readable image") from exc
    sc = xray.scores(img)
    return {"scores": sc, "xray": XrayInfo(**xray.for_explanation(sc)).model_dump(),
            "note": "Scores, not probabilities. Not a diagnosis."}
