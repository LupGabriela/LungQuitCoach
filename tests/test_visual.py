"""3D lung illustration: staging rules, API, GLB builder, viewer files."""
import json
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas import Questionnaire, Spirometry
from app.visual.lung_stage import (COPDGENE_COUNTS, GRADE_RATE, build_visual, distribution,
                                   gold_grade, grade_at, grade_rate, group_counts, median_grade,
                                   morph_weights, stage_from_grade, start_grade)

client = TestClient(app)
VIEWER = Path(__file__).resolve().parents[1] / "app" / "static" / "viewer"


def q(**kw):
    d = dict(age=58, education=4, bmi=27, smoking_status="current", cigs_per_day=20,
             smoking_years=35)
    d.update(kw)
    return Questionnaire(**d)


def test_copdgene_table_matches_the_paper_totals():
    # El Kaddouri et al. 2021, Table 2: column totals and 4166 participants
    assert group_counts(tuple(COPDGENE_COUNTS)) == (1641, 771, 812, 547, 290, 105)
    assert sum(group_counts(tuple(COPDGENE_COUNTS))) == 4166
    assert sum(group_counts(("GOLD1", "GOLD2", "GOLD3", "GOLD4"))) == 1655   # COPD group
    # 44 % of GOLD 0 smokers have trace or worse emphysema
    assert 1 - distribution(group_counts(("GOLD0",)))["absent"] == pytest.approx(0.441, abs=0.001)


@pytest.mark.parametrize("rows,median", [(("GOLD0",), 0), (("PRISm",), 1), (("GOLD1",), 2),
                                         (("GOLD2",), 2), (("GOLD3",), 3), (("GOLD4",), 4)])
def test_median_grade_per_gold_group(rows, median):
    assert median_grade(group_counts(rows)) == median


def test_median_grade_edge_cases():
    assert median_grade((1, 1)) == 0          # exactly 50 % reached at grade 0
    assert median_grade((0, 0, 0, 0, 0, 3)) == 5


def test_start_grade_from_questionnaire():
    assert start_grade(q(cigs_per_day=10, smoking_years=10)) == (0.0, "questionnaire_low_exposure")
    assert start_grade(q(cigs_per_day=20, smoking_years=10)) == (1.0, "questionnaire")   # 10 pack-years
    assert start_grade(q(cigs_per_day=5, smoking_years=5, copd=True)) == (2.0, "questionnaire_copd")
    # without a lung-function test the picture never starts above "mild"
    assert start_grade(q(cigs_per_day=60, smoking_years=50, copd=True))[0] == 2.0


@pytest.mark.parametrize("ratio,pct,grade", [(0.75, 40, None), (0.65, 85, 1), (0.65, 80, 1),
                                             (0.65, 79, 2), (0.6, 50, 2), (0.6, 49, 3),
                                             (0.5, 30, 3), (0.5, 29, 4)])
def test_gold_grades(ratio, pct, grade):
    assert gold_grade(Spirometry(fev1_fvc=ratio, fev1_pct_predicted=pct)) == grade


def test_spirometry_overrides_questionnaire():
    sp = Spirometry(fev1_fvc=0.5, fev1_pct_predicted=25)
    assert start_grade(q(spirometry=sp)) == (4.0, "spirometry_gold_4")
    assert start_grade(q(spirometry=Spirometry(fev1_fvc=0.8, fev1_pct_predicted=95))) == \
        (0.0, "spirometry_no_obstruction")
    assert start_grade(q(spirometry=Spirometry(fev1_fvc=0.8, fev1_pct_predicted=70))) == \
        (1.0, "spirometry_prism")


def test_pace_follows_the_evidence():
    # cohort average must reproduce 0.26 grades per 5 years with 49 % current smokers
    avg = 0.49 * GRADE_RATE["continue"] + 0.51 * GRADE_RATE["quit_now"]
    assert avg * 5 == pytest.approx(0.26)
    assert GRADE_RATE["continue"] == pytest.approx(2 * GRADE_RATE["quit_now"])
    former = q(smoking_status="former", quit_years=5)
    assert grade_rate(former, "continue") == GRADE_RATE["quit_now"]
    with pytest.raises(ValueError):
        grade_rate(q(), "increase")  # no evidence for a faster pace, so no picture


def test_grade_is_capped_never_negative_and_maps_to_stage():
    assert grade_at(4.9, 50, 0.07) == 5.0
    assert grade_at(2.0, 0, 0.07) == 2.0
    with pytest.raises(ValueError):
        grade_at(0, -1, 0.07)
    assert stage_from_grade(0) == 0 and stage_from_grade(5) == 3


def test_basis_text_for_spirometry():
    v = build_visual(q(spirometry=Spirometry(fev1_fvc=0.6, fev1_pct_predicted=60)))
    assert v["start_basis_text"] == "lung-function test (GOLD grade 2)"
    assert v["start_grade"] == 2.0 and v["start_group_distribution"]["mild"] == 0.259


def test_quitting_never_shows_more_damage_than_continuing():
    v = build_visual(q(), years=tuple(range(8)))
    for a, b in zip(v["scenarios"]["quit_now"]["points"], v["scenarios"]["continue"]["points"]):
        assert a["grade"] <= b["grade"] and a["stage"] <= b["stage"]
    assert v["scenarios"]["continue"]["points"][0]["grade"] == v["start_grade"]
    grades = [p["grade"] for p in v["scenarios"]["quit_now"]["points"]]
    assert grades == sorted(grades)          # the grade never goes down


def test_points_carry_grade_names_and_evidence_flags():
    v = build_visual(q())
    p0 = v["scenarios"]["continue"]["points"][0]
    assert p0["fleischner"] == "trace" and p0["grade_name"] == "very slight"
    assert v["within_evidence_range"] is True and len(v["sources"]) >= 4
    young = build_visual(q(age=30, cigs_per_day=5, smoking_years=5))
    assert young["within_evidence_range"] is False and young["start_group_distribution"] is None
    assert v["range_warning"] is None and "outside" in young["range_warning"]
    assert "0800 878 673" in v["quit_help"] and "1 in 4" in v["notes"]
    assert set(v["scenarios"]) == {"quit_now", "continue"}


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
    assert "GOLD" not in v["start_basis_text"] and "10 or more pack-years" in v["start_basis_text"]
    assert ro["grade_names"][0] == "fără afectare vizibilă"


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
