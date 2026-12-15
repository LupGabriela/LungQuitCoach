# Lung Health & Quit Coach - research prototype (works + 3D illustration)

**Research prototype, not a medical device. It gives no diagnosis.** It is tested only on
fictional cases and public, de-identified images.

## What the prototype does

| Module | File | Status |
|---|---|---|
| PLCOm2012 6-year lung cancer risk (Tammemägi et al., NEJM 2013) | `app/risk/plcom2012.py` | done, unit-tested against the published worked example |
| Scenario engine: quit now / continue / increase at 3, 5, 7 years | `app/risk/scenarios.py` | done |
| Structured result (data contract) | `app/schemas.py`, `app/result.py` | done |
| Explanation pipeline: markers → verifier → one retry → fixed template | `app/explain/` | done (LLM client for Ollama included; not run in CI) |
| Chest X-ray scores (TorchXRayVision DenseNet-121 "all") | `app/imaging/xray.py` | done, optional dependency |
| REST API (`/health`, `/risk`, `/explain`, `/xray`, `/visual`) | `app/main.py` | done |
| 3D lung illustration on the Fleischner emphysema scale: start grade from COPDGene data, evidence-based pace per scenario (see `docs/3d-stage-evidence.md`) | `app/visual/lung_stage.py` | done, unit-tested; 3D shapes still to be matched to the grades |
| 3D viewer (three.js): scenario compare, year slider, slideshow, PNG/WebM export with burned-in label | `app/static/viewer/` | done (procedural lung model) |
| GLB builder with illustrative morph targets: procedural / public-CT masks (TotalSegmentator) / OBJ | `tools/lung3d/` | done; CT route tested on synthetic masks only |
| Case-study experiments E1, E4, E5 | `experiments/` | done on initial data |

## Run locally (Windows + WSL2, Linux or macOS)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest                                         # 136 tests
uvicorn app.main:app --reload                            # API docs: http://localhost:8000/docs
                                                         # 3D viewer: http://localhost:8000/viewer/
```

Optional X-ray module (CPU only):

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-xray.txt
```

Optional local LLM: install Ollama, run `ollama pull qwen3:4b-instruct`, then start the API with
`LLM_BACKEND=ollama`. Without it the API always uses the checked template.

## Experiments (case study)

```bash
python -m experiments.e1_verifier --n 100 --seed 2026 --tag run7_v6   # verifier vs baseline
python -m experiments.happy_flow --cases 10                # real local LLMs (Ollama), 40-70 minutes
python -m experiments.e4_xray_robustness IMG1.png IMG2.png # score change under 18 degradations
python -m experiments.e5_timing --n 100                    # run time + template readability
```

Results are written to `experiments/results/`. All E1 runs are kept on purpose: run 1 used
verifier v1, runs 2–3 v2 / v2.1, run 4a v2.1 on the new unseen sets (test_c, correct_b), and
run 4b verifier v3 (see the git log for what changed and why). Verifier v4 was written after the first
run with real LLMs (`happy_flow_2026-12-15_142642.json`, kept as the "before" run): v3 accepted three
unusable texts. Run 5 repeats E1 with v4; its scores are the same as run 4b, because the planted E1
errors do not contain the mistakes the real models made. Verifier v5 and a prompt without a full
example text came after the second run (`happy_flow_2026-12-15_144757.json`), where the drafts were
77-100% copies of the example. Run 6 repeats E1 with v5; its scores did not change.
Third run (`happy_flow_2026-12-15_145752.json`, 40 texts): 8 accepted, none good enough to show. Its
10 cases gave only 3 different prompts per language, so they are not 10 independent cases. After it,
the prompt got background about the person and one task per sentence, every case has its own prompt,
and verifier v6 rejects run-on text and X-ray findings that the LLM invents. E1 run 7 repeats E1 with
v6. Only test:finding changed (0.37 to 1.00), and this is not a blind result: those wordings ("spot",
"shadow") were already known when v6 was written.

The two X-ray images used in E4 are NIH ChestX-ray14 images shipped in the TorchXRayVision
repository's `tests/` folder (`00000001_000.png`, `00027426_000.png`). Copy them into
`experiments/data/` (this folder is not committed).

## 3D lung illustration

The viewer shows an **illustration, not a prediction**: no validated model predicts what a
person's lungs will look like. Why OsiriX, X-ray-to-3D and generated "future" images were not
used, with sources: `docs/3d-visual-feasibility.md`. How to build a lung model from a public
CT: `tools/lung3d/README.md`.

## Docker

```bash
docker build -t lung-quit-coach .
docker run -p 8000:8000 lung-quit-coach
# or
docker compose up --build
```

## Continuous integration

`.github/workflows/ci.yml` runs the tests and a small E1 experiment on every push, then builds the
Docker image and smoke-tests the container.

## Deployment plan (summary)

1. **Local install** (main mode, also for the defence demo): clone, create the venv, run
   `uvicorn`, or run the Docker image. Works offline.
2. **Public demo server**: a small Linux VM (for example from the Azure for Students credit) with
   Docker Compose; a reverse proxy with automatic HTTPS (Caddy) in front of port 8000; a DNS name
   pointing at the VM. Only fictional demo cases; no data is stored.

## Licences of reused material

- TorchXRayVision: Apache-2.0 (main library; model weights have their own terms).
- three.js r187 (vendored in `app/static/viewer/libs/`): MIT, see `THREE_LICENSE.txt`.
- TotalSegmentator (optional, for the CT-based lung model): Apache-2.0; LIDC-IDRI data: CC BY 3.0.
- BodyParts3D (optional 3D lung model): CC BY 4.0, credit "BodyParts3D, © The Database Center for
  Life Science licensed under CC Attribution 4.0 International".

## AI assistance

This project was developed with the help of Claude, an AI assistant made by Anthropic. It was used,
under my direction, to write and test code, run the experiments and check sources. All experiment
numbers in the thesis come from the code and result files in this repository, and every source was
checked against an official or primary page (see `docs/source-check/`).
