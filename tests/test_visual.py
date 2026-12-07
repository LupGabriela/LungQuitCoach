"""3D lung illustration: staging rules (thesis plan 8.5.2), API, GLB builder, viewer files."""
import json
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas import Questionnaire, Spirometry
from app.visual.lung_stage import (build_visual, gold_grade, morph_weights, pace_years,
                                   start_stage, stage_at)

client = TestClient(app)
VIEWER = Path(__file__).resolve().parents[1] / "app" / "static" / "viewer"


def q(**kw):
    d = dict(age=58, education=4, bmi=27, smoking_status="current", cigs_per_day=20,
             smoking_years=35)
    d.update(kw)
    return Questionnaire(**d)


def test_start_stage_from_questionnaire():
    assert start_stage(q(cigs_per_day=10, smoking_years=10)) == (0.0, "questionnaire")  # 5 pack-years
    assert start_stage(q(cigs_per_day=20, smoking_years=20))[0] == 1.0                 # 20 pack-years
    assert start_stage(q(cigs_per_day=5, smoking_years=5, copd=True))[0] == 1.0
    # without a lung-function test the picture never starts above "mild"
    assert start_stage(q(cigs_per_day=60, smoking_years=50, copd=True))[0] == 1.0


@pytest.mark.parametrize("ratio,pct,grade", [(0.75, 40, None), (0.65, 85, 1), (0.65, 80, 1),
                                             (0.65, 79, 2), (0.6, 50, 2), (0.6, 49, 3),
                                             (0.5, 30, 3), (0.5, 29, 4)])
def test_gold_grades(ratio, pct, grade):
    assert gold_grade(Spirometry(fev1_fvc=ratio, fev1_pct_predicted=pct)) == grade


def test_spirometry_overrides_questionnaire_and_gold4_maps_to_3():
    sp = Spirometry(fev1_fvc=0.5, fev1_pct_predicted=25)
    assert start_stage(q(spirometry=sp)) == (3.0, "spirometry_gold_4")
    no_obs = Spirometry(fev1_fvc=0.8, fev1_pct_predicted=95)
    assert start_stage(q(spirometry=no_obs))[0] == 0.0


def test_pace_and_cap():
    assert pace_years(q(), "continue") == 5 and pace_years(q(), "increase") == 5
    assert pace_years(q(), "quit_now") == 10
    former = q(smoking_status="former", quit_years=5)
    assert pace_years(former, "increase") is None and pace_years(former, "continue") == 10
    assert stage_at(1.0, 5, 5) == 2.0 and stage_at(2.5, 7, 5) == 3.0
    with pytest.raises(ValueError):
        stage_at(0, -1, 5)


def test_basis_text_for_spirometry():
    v = build_visual(q(spirometry=Spirometry(fev1_fvc=0.6, fev1_pct_predicted=60)))
    assert v["start_basis_text"] == "lung-function test (GOLD grade 2)"


def test_quitting_never_shows_more_damage_than_continuing():
    v = build_visual(q(), years=tuple(range(8)))
    for a, b in zip(v["scenarios"]["quit_now"]["points"], v["scenarios"]["continue"]["points"]):
        assert a["stage"] <= b["stage"]
    assert v["scenarios"]["continue"]["points"][0]["stage"] == v["start_stage"]


def test_morph_weights_are_cumulative_increments():
    assert morph_weights(0) == {"stage_mild": 0, "stage_moderate": 0, "stage_severe": 0}
    assert morph_weights(1.5) == {"stage_mild": 1, "stage_moderate": 0.5, "stage_severe": 0}
    assert morph_weights(3) == {"stage_mild": 1, "stage_moderate": 1, "stage_severe": 1}


def test_visual_endpoint_labels_and_romanian():
    body = {"age": 58, "education": 4, "bmi": 27, "smoking_status": "current",
            "cigs_per_day": 20, "smoking_years": 35}
    r = client.post("/visual", json=body)
    assert r.status_code == 200
    v = r.json()
    assert v["kind"] == "illustration" and v["watermark"] == "ILLUSTRATION - NOT A PREDICTION"
    assert [p["year"] for p in v["scenarios"]["continue"]["points"]] == list(range(8))
    ro = client.post("/visual", json=dict(body, language="ro")).json()
    assert ro["watermark"].startswith("ILUSTRAȚIE") and "nu o imagine" in ro["legend"]
    former = client.post("/visual", json=dict(body, smoking_status="former", quit_years=3)).json()
    assert set(former["scenarios"]) == {"quit_now"}
    assert former["scenarios"]["quit_now"]["label"] == "If you stay smoke-free"
    assert "GOLD" not in v["start_basis_text"] and "20 pack-years" in v["start_basis_text"]


def test_visual_endpoint_rejects_bad_spirometry():
    body = {"age": 58, "education": 4, "bmi": 27, "smoking_status": "current",
            "cigs_per_day": 20, "smoking_years": 35, "spirometry": {"fev1_fvc": 1.4,
                                                                    "fev1_pct_predicted": 70}}
    assert client.post("/visual", json=body).status_code == 422


def test_risk_number_unchanged_by_spirometry():
    body = {"age": 62, "education": 4, "bmi": 27, "smoking_status": "former",
            "cigs_per_day": 80, "smoking_years": 27, "quit_years": 10}
    a = client.post("/risk", json=body).json()["plco"]["risk_6y"]
    b = client.post("/risk", json=dict(body, spirometry={"fev1_fvc": 0.5,
                                                         "fev1_pct_predicted": 40})).json()
    assert a == b["plco"]["risk_6y"]


def test_viewer_is_served_with_its_model():
    assert client.get("/viewer/").status_code == 200
    assert "ILLUSTRATION - NOT A PREDICTION" in client.get("/viewer/").text
    assert client.get("/viewer/models/lungs.glb").status_code == 200
    assert client.get("/viewer/libs/three.module.js").status_code == 200


def _read_glb(path: Path) -> dict:
    data = path.read_bytes()
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF" and version == 2 and total == len(data)
    n, kind = struct.unpack_from("<I4s", data, 12)
    assert kind == b"JSON"
    return json.loads(data[20:20 + n])


def test_shipped_glb_has_named_morph_targets():
    g = _read_glb(VIEWER / "models" / "lungs.glb")
    lungs = [m for m in g["meshes"] if "targets" in m["primitives"][0]]
    assert len(lungs) == 2
    for m in lungs:
        assert m["extras"]["targetNames"] == ["stage_mild", "stage_moderate", "stage_severe"]
        assert len(m["primitives"][0]["targets"]) == 3
    assert g["asset"]["extras"]["label"] == "ILLUSTRATION - NOT A PREDICTION"


def test_builder_procedural_roundtrip(tmp_path):
    pytest.importorskip("skimage")
    pytest.importorskip("trimesh")
    from tools.lung3d.build_glb import main
    info = main(["--out", str(tmp_path / "l.glb"), "--step-mm", "8"])
    assert info["parts"]["right_lung"]["morph_targets"] == 3
    g = _read_glb(tmp_path / "l.glb")
    # morph deltas must be non-zero (the stages really change the shape)
    acc = g["accessors"][g["meshes"][0]["primitives"][0]["targets"][2]["POSITION"]]
    assert max(abs(x) for x in acc["max"] + acc["min"]) > 1e-4
