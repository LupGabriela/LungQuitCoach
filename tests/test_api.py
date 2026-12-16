"""Integration tests: HTTP requests through the FastAPI app."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

Q = {"age": 62, "race": "white", "education": 4, "bmi": 27, "smoking_status": "former",
     "cigs_per_day": 80, "smoking_years": 27, "quit_years": 10}


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_risk_endpoint_reproduces_worked_example():
    r = client.post("/risk", json=Q)
    assert r.status_code == 200
    body = r.json()
    assert abs(body["plco"]["risk_6y"] - 0.01750922) < 1e-8
    assert body["plco"]["display"] == "1.8 in 100"
    assert "increase" not in body["scenarios"]  # former smoker


def test_risk_endpoint_rejects_bad_input():
    bad = dict(Q, smoking_status="current", quit_years=5)
    assert client.post("/risk", json=bad).status_code == 422
    assert client.post("/risk", json=dict(Q, education=9)).status_code == 422


def test_explain_endpoint_returns_checked_text():
    r = client.post("/explain", json={"questionnaire": dict(Q, smoking_status="current",
                                                            quit_years=0)})
    assert r.status_code == 200
    exp = r.json()["explanation"]
    assert exp["source"] == "template"  # no LLM configured in CI
    assert "{" not in exp["text"] and "in 100" in exp["text"]


def test_llm_text_carries_ai_notice(monkeypatch):
    import app.main as m
    from tests.fakes import FakeLLM
    good = "Your chance of lung cancer over the next {plco.horizon} is {plco.display}."
    monkeypatch.setattr(m, "_llm", lambda: FakeLLM([good]))
    r = client.post("/explain", json={"questionnaire": Q})
    body = r.json()
    assert body["explanation"]["source"] == "llm" and "AI system" in body["ai_notice"]


def test_free_text_finding_names_are_rejected():
    # regression: finding names used to be pasted into the text unchecked
    bad = {"questionnaire": Q, "xray": {"provided": True, "flagged": ["you are safe"]}}
    assert client.post("/explain", json=bad).status_code == 422
    ok = {"questionnaire": Q, "xray": {"provided": True, "flagged": ["Nodule"]}}
    assert client.post("/explain", json=ok).status_code == 200


def test_impossible_smoking_history_rejected():
    bad = dict(Q, age=50, smoking_years=45, quit_years=20)
    assert client.post("/risk", json=bad).status_code == 422


def test_tiny_or_non_finite_cigarette_counts_rejected():
    # 0.02 cigarettes a day used to crash the model with OverflowError (HTTP 500)
    for cpd in (0.02, 0.5):
        assert client.post("/risk", json=dict(Q, cigs_per_day=cpd)).status_code == 422
    body = '{"age": 62, "education": 4, "bmi": NaN, "smoking_status": "former", ' \
           '"cigs_per_day": 20, "smoking_years": 27, "quit_years": 10}'
    r = client.post("/risk", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422


def _fake_xray(monkeypatch, scores):
    import app.main as m
    monkeypatch.setattr(m.xray, "available", lambda: True)
    monkeypatch.setattr(m.xray, "scores", lambda img: scores)


def _png(w=64, h=64):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("L", (w, h)).save(buf, format="PNG")
    return buf.getvalue()


def test_xray_upload_limits(monkeypatch):
    import app.main as m
    _fake_xray(monkeypatch, {"Edema": 0.1})
    monkeypatch.setattr(m, "MAX_UPLOAD_BYTES", 100)
    assert client.post("/xray", files={"file": ("a.png", b"x" * 101)}).status_code == 413
    monkeypatch.setattr(m, "MAX_UPLOAD_BYTES", 25 * 1024 * 1024)
    monkeypatch.setattr(m, "MAX_PIXELS", 1000)
    assert client.post("/xray", files={"file": ("a.png", _png(64, 64))}).status_code == 413
    assert client.post("/xray", files={"file": ("a.txt", b"not an image")}).status_code == 400


def test_xray_never_names_cancer_labels_or_uncertain_scores(monkeypatch):
    _fake_xray(monkeypatch, {"Nodule": 0.9, "Mass": 0.1, "Edema": 0.7, "Effusion": 0.52,
                             "Pneumonia": 0.2})
    body = client.post("/xray", files={"file": ("a.png", _png())}).json()["xray"]
    assert body == {"provided": True, "flagged": ["Edema"], "not_flagged": ["Pneumonia"],
                    "doctor_check": True}
