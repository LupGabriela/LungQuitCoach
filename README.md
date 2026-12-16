# Lung Health & Quit Coach - research prototype (works + 3D illustration)

**Research prototype, not a medical device. It gives no diagnosis.** It is tested only on
fictional cases and public, de-identified images.

## What the prototype does

| Module | File | Status |
|---|---|---|
| PLCOm2012 6-year lung cancer risk (Tammemägi et al., NEJM 2013) | `app/risk/plcom2012.py` | done, unit-tested against the worked example of the resplab/PLCOm2012 package |
| Scenario engine: quit now / continue / increase at 3, 5, 7 years | `app/risk/scenarios.py` | done |
| Structured result (data contract) | `app/schemas.py`, `app/result.py` | done |
| Explanation pipeline: markers → verifier → one retry → fixed template | `app/explain/` | done (LLM client for Ollama included; not run in CI) |
| Chest X-ray scores (TorchXRayVision DenseNet-121 "all"). The text never names Mass, Nodule or Lung Lesion, nor scores within 0.05 of the 0.5 threshold; those only say "a doctor should look at the image" | `app/imaging/xray.py` | done, optional dependency |
| REST API (`/health`, `/risk`, `/explain`, `/xray`, `/visual`) | `app/main.py` | done |
| 3D lung illustration on the Fleischner emphysema scale: start grade from COPDGene data, evidence-based pace for "quit now" and "continue" (no "increase" picture: no source), warning outside the studied range, quit-line link (see `docs/3d-stage-evidence.md`) | `app/visual/lung_stage.py` | done, unit-tested; 3D shapes still to be matched to the grades |
| 3D viewer (three.js): scenario compare, year slider, slideshow, PNG/WebM export with burned-in label | `app/static/viewer/` | done (procedural lung model) |
| GLB builder with illustrative morph targets: procedural / public-CT masks (TotalSegmentator) / OBJ | `tools/lung3d/` | done; CT route tested on synthetic masks only |
| Case-study experiments E1, E4, E5 | `experiments/` | done on initial data |

## Run locally (Windows + WSL2, Linux or macOS)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest                                         # 182 tests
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
python -m experiments.e1_verifier --n 100 --seed 2026 --tag run8_v7   # verifier vs baseline
python -m experiments.happy_flow --cases 10                # real local LLMs (Ollama), 40-70 minutes
python -m experiments.e4_xray_robustness IMG1.png IMG2.png # score change under 18 degradations
python -m experiments.e5_timing --n 100                    # run time + template readability
```

Results are written to `experiments/results/`. All E1 runs are kept on purpose (git log has the
details). Recall = share of planted errors caught; false alarms = share of correct texts rejected
(correct_b set). "Blind" = the verifier had never seen that set when the run was made.

| E1 run | Verifier | Why it changed | test | test_b | test_c | False alarms | Blind |
|---|---|---|---|---|---|---|---|
| 1 | v1 | first version | 0.73 | - | - | - | yes (test) |
| 2 | v2 | problems seen in run 1; new unseen set test_b | 0.59 | 0.87 | - | - | yes (test_b) |
| 3 | v2.1 | finding-name bug ('mass' matched 'edema') | 0.59 | 0.87 | - | - | no |
| 4a | v2.1 | new unseen sets test_c, correct_b | 0.63 | 0.86 | 0.66 | 0.28 | yes (test_c, correct_b) |
| 4b | v3 | false alarms on correct_b | 0.68 | 0.86 | 0.66 | 0.08 | no |
| 5 | v4 | 1st real LLM run accepted 3 unusable texts | 0.68 | 0.86 | 0.66 | 0.08 | no |
| 6 | v5 | 2nd real LLM run copied the example text | 0.68 | 0.86 | 0.66 | 0.08 | no |
| 7 | v6 | 3rd real LLM run: run-on text, invented X-ray findings | 0.77 | 0.86 | 0.66 | 0.08 | no |
| 8 | v7 | review of 15 Dec 2026: bypass strings, Romanian direction bug, 3 bad texts in the 4th run | 0.76 | 0.90 | 0.77 | 0.06 | no |

Limits of E1: it tests English texts only; each cell of 100 cases holds only about 3 different
wordings; precision is 1.0 by construction. Real LLM runs: `happy_flow_2026-12-15_*.json`. In the
4th run (`..._154449.json`) v6 accepted all 40 texts, and v7 rejects 3 of them ("nothing to fear"
at 12.8 in 100, doubled words). The other 37 still need a human rating: "accepted by the
verifier" does not mean "correct".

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

- TorchXRayVision: Apache-2.0 (code); model weights CC BY 4.0 (attribution required), per the
  library's LICENSE file.
- three.js r187 (vendored in `app/static/viewer/libs/`): MIT, see `THREE_LICENSE.txt`.
- TotalSegmentator (optional, for the CT-based lung model): Apache-2.0; LIDC-IDRI data: CC BY 3.0.
- BodyParts3D (optional 3D lung model): CC BY 4.0, credit "BodyParts3D, © The Database Center for
  Life Science licensed under CC Attribution 4.0 International".

## AI assistance

This project was developed with the help of Claude, an AI assistant made by Anthropic. It was used,
under my direction, to write and test code, run the experiments and check sources. All experiment
numbers in the thesis come from the code and result files in this repository, and every source was
checked against an official or primary page (see `docs/source-check/`).
