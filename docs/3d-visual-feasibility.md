# OsiriX, 3D lungs, "future" images and synthetic data: what is possible

Research done on 20 Nov 2026, then checked by a separate fact-check pass (10 corrections applied). Every claim links to the page it was checked on. Anything not
verified is listed at the end. Quotes are kept short; the rest is paraphrased.

## 1. Short answers

| Idea | Possible? | What to do instead |
|---|---|---|
| Use OsiriX in the thesis app | No: Mac-only, proprietary, no API for a web app | 3D Slicer / TotalSegmentator / three.js (free, Windows) |
| Turn the patient's chest X-ray into 3D | Not reliably: research-only, not validated, trained on synthetic X-rays | Show a typical lung from a public CT, clearly labelled |
| Show "future lungs" under each scenario | Not as a prediction (no validated model exists) | Illustration whose stage follows the thesis rules (8.5.2), with the numbers shown first |
| Slideshow / video | Yes | Built into the viewer (Record slideshow, PNG export) |
| Generate images to train the SLM/LLM | Not valid as prediction (circular); risk of model collapse | Use synthetic data only to TEST the verifier and robustness |

## 2. OsiriX and Horos

- **Platforms.** OsiriX runs only on a Mac with macOS. https://www.osirix-viewer.com/support/faq/
  - There is an iPhone/iPad/visionOS app, OsiriX HD. https://apps.apple.com/app/id419227089
  - No Windows, Linux or web version was found.
- **Editions.**
  - OsiriX MD is commercial, "from $69.99/mo", with no education discount. https://www.osirix-viewer.com/osirix/osirix-md/ and https://www.osirix-viewer.com/support/faq/
  - It is FDA 510(k) K101342 and CE class IIa. https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfPMN/pmn.cfm?ID=K101342 , https://www.osirix-viewer.com/resources/certifications/
  - OsiriX Lite is the free demo with limited features. Its 3D tools are marked "Demo" and images carry a "NOT FOR MEDICAL USAGE" tag. https://www.osirix-viewer.com/osirix/osirix-md/
- **What 3D needs.**
  - Volume rendering, MPR and surface rendering work on slice stacks (CT, MRI, PET). Its features are listed at https://www.osirix-viewer.com/resources/technical-sheet/ . Its performance examples are CT series such as a thoracic CT of 760 images. https://www.osirix-viewer.com/osirix/osirix-md/
  - A single chest X-ray is one 2D projection, so there is nothing to render in 3D. No OsiriX page claims otherwise.
- **Future appearance.** There is no simulation or "future appearance" feature in the feature list (same technical sheet).
- **Licence.** OsiriX Lite "may not be redistributed, sold or commercially used". Research users are asked to credit it in publications. https://www.osirix-viewer.com/osirix/osirix-md/download-osirix-lite/
- **Sample data.** The OsiriX DICOM sample library needs a paid membership. Its datasets are for "research and teaching" and may not be redistributed. https://www.osirix-viewer.com/resources/dicom-image-library/
- **Horos.** Horos is the free, open-source fork (LGPL-3.0). It is also Mac-only. https://github.com/horosproject/horos , https://horosproject.org/faqs/

**Verdict.**
- OsiriX does what you saw (3D, colours, surface models) from CT/MRI, not from X-rays, and it predicts nothing.
- It cannot run on your Windows laptop or inside your app.
- 3D Slicer does the same kind of work on Windows, for free.

## 3. Chest X-ray to 3D (research methods)

- **Why it is hard.**
  - A single projection loses depth. Henzler et al. note that many different 3D volumes give the same 2D X-ray. https://arxiv.org/pdf/1710.04867
  - Ying et al. (X2CT-GAN) write that one X-ray is "subject to too much ambiguity" (paper PDF, Related Work). https://openaccess.thecvf.com/content_CVPR_2019/papers/Ying_X2CT-GAN_Reconstructing_CT_From_Biplanar_X-Rays_With_Generative_Adversarial_Networks_CVPR_2019_paper.pdf
- **What these methods output.** They output a plausible average anatomy learned from training data, not a measurement of the person.

| Method | Views | Code / weights | Notes |
|---|---|---|---|
| X2CT-GAN (Ying et al., CVPR 2019) | 1 or 2 | https://github.com/kylekma/X2CT (LICENSE file: LGPL-3.0; README says GPLv3) | 128³ output; trained on LIDC-IDRI synthetic X-rays (DRRs); PyTorch 0.4 era |
| PerX2CT (Kyung et al., ICASSP 2023) | 2 | https://github.com/dek924/perx2ct ; weights CC BY-NC 4.0 https://huggingface.co/KAISTEdlab/PerX2CT | best maintained option; real X-rays judged only by eye |
| XctDiff (Bai et al., arXiv 2024) | 1 | linked from https://arxiv.org/html/2406.04679v2 | diffusion; synthetic X-rays |
| DiffuX2CT (Liu et al., ECCV 2024) | 2 | no code | trained on 2×A800 GPUs |
| MedNeRF (Corona-Figueroa et al., EMBC 2022) | 1 | https://github.com/abrilcf/mednerf (MIT) | outputs new 2D views, not a CT volume |

- **Clinical validation.** None of these methods is clinically validated. X2CT-GAN says it does not aim to replace CT. DiffuX2CT notes it may not synthesise small structures such as nodules.
- **Why it is not a patient feature.** Showing the output as "your lungs" would be misleading. It would also push the app towards a medical-device purpose (prediction/prognosis is in the MDR definition of a medical device, Art. 2(1)). https://eur-lex.europa.eu/eli/reg/2017/745/oj
- **Feasibility on free GPUs.**
  - Training any of these from scratch is beyond free GPU quotas.
  - Running PerX2CT inference on Colab is possible as a side experiment. It should be described in the thesis as related work, not shown to users.

## 4. The free pipeline (what was implemented)

- **3D Slicer.**
  - BSD-style licence; runs on Windows, macOS and Linux; "NOT approved for clinical use". https://slicer.readthedocs.io/en/latest/user_guide/about.html
  - Exports segmentations to STL/OBJ. https://slicer.readthedocs.io/en/latest/user_guide/modules/segmentations.html
  - Its ScreenCapture module records rotations and slice sweeps as video or GIF. https://slicer.readthedocs.io/en/5.8/user_guide/modules/screencapture.html
  - Good for one-off figures. Not needed by the app.
- **TotalSegmentator.** https://github.com/wasserth/TotalSegmentator
  - Code is Apache-2.0. The `total` task segments the 5 lung lobes and the trachea and is free to use.
  - It runs on CPU with `--fast` (3 mm model). The README quotes about 30 s on GPU and 70 s on CPU for a large CT with `-ml -f -sl -ro 1` (fast model plus other options), not for the exact command used here.
  - The 3D Slicer extension page gives about 1 minute in fast mode and 40-50 minutes at full resolution without a GPU. https://github.com/lassoan/SlicerTotalSegmentator
  - It has no emphysema task.
- **Data.**
  - LIDC-IDRI (TCIA) is CC BY 3.0, about 125 GB in full. Download one series only. https://wiki.cancerimagingarchive.net/x/rgAe
  - NLST CT on TCIA is CC BY 4.0. https://wiki.cancerimagingarchive.net/x/-oJY
  - Avoid MosMedData: CC BY-NC-ND 3.0 forbids derived meshes. https://academictorrents.com/details/f2175c4676e041ea65568bb70c2bcd15c7325fd2
- **Web display.**
  - three.js (MIT) sets morph weights through `morphTargetInfluences`. https://threejs.org/docs/pages/Mesh.html
  - NiiVue (BSD-2-Clause) can show a real CT volume in the browser if you want that later. https://github.com/niivue/niivue
- **Implemented in this repository.**
  - `POST /visual` gives the stages from the thesis plan 8.5.2 (`app/visual/lung_stage.py`).
  - The viewer is at `/viewer/`, with compare mode, a slideshow, PNG/WebM export and the burned-in label.
  - The GLB builder covers procedural lungs, CT masks and OBJ (`tools/lung3d/`).
  - A Colab/Kaggle notebook goes from public CT to GLB.

## 5. "Future lung" images and generative models

- **RoentGen.**
  - Stanford's text-to-chest-X-ray model. https://arxiv.org/abs/2211.12737v1
  - Weights are gated behind MIMIC-CXR credentialing, and its images are for research and education only. https://huggingface.co/StanfordAIMI/roent-gen-v1-0
- **Cheff.** A report-conditioned CXR diffusion model. Its authors note that inpainting fills a removed region with the most likely content, not the true content. https://arxiv.org/abs/2303.11224v1
- **Longitudinal models.**
  - BiomedJourney (counterfactual CXR from a progression text): https://arxiv.org/abs/2310.10765
  - EHRXDiff (future CXR from a prior CXR plus EHR events; MIT weights): https://huggingface.co/dek924/ehrxdiff
  - TADM (brain MRI only): https://arxiv.org/abs/2406.12411v1
  - No published model predicts lung images under smoking scenarios (quit, continue, increase), and none is validated for a person's own lungs.
- **What the real data says.** This is what the illustration may honestly be based on:
  - Lung Health Study: sustained quitters lost less than 27 mL of FEV1 per year, continuing smokers about 60 mL. So the 2× pace in 8.5.2 is, if anything, cautious. https://www.clinician.com/articles/27686-smoking-and-lung-function-of-lung-health-study-participants-after-11-years
  - COPDGene 10-year CT: current smokers with more than trace emphysema had the largest fall in adjusted lung density, about 1.4 g/L per year in years 1-5 and 0.9 in years 6-10. https://acil.bwh.harvard.edu/quantitative-ct-evaluation-emphysema-progression-over-10-years-copdgene-study.html
  - ECLIPSE (3 years, 1,928 people with COPD): lung density fell 1.13 g/L per year on average, and an extra 0.29 g/L per year in current versus former smokers. https://cris.maastrichtuniversity.nl/en/publications/the-presence-and-progression-of-emphysema-in-copd-as-determined-b
  - Fletcher & Peto (BMJ 1977): quitting does not give back lung function already lost, but the later decline returns to the normal rate (summary: https://www.ipcrg.org/node/704 ; the BMJ page itself was not opened).
  - Some smoking-related CT findings regress after quitting (partial regression of RB-ILD). In one reported series the ground-glass disappeared and only the emphysema remained (review: https://link.springer.com/10.1007/s11604-017-0713-0 ).
  - So "quit" should mean slower progression, never "the lung heals". The implemented stages follow this: quit_now is never worse than continue, and stages never go down.

## 6. Generating images to build a database and train the SLM/LLM

- **Circularity.** Images made from your own rules (for example "continue -> more damage") can only teach a model those same rules back. Its "predictions" would add nothing, and testing on more generated images would only show that it copies its inputs.
- **Model collapse.** Training on model-generated data causes "irreversible defects" in which the tails of the real distribution disappear (Shumailov et al., Nature 2024). https://www.pure.ed.ac.uk/ws/portalfiles/portal/460496122/ShumailovEtalNature2024AIModelsCollapseWhen.pdf
- **Qwen3-4B cannot see images.** It is text-only. https://huggingface.co/Qwen/Qwen3-4B/tree/main
  - Image-capable small models are mostly research-only:
    - Qwen2.5-VL-3B: Qwen Research License. https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct/blob/main/LICENSE
    - LLaVA-Med: research use only, not for clinical care. https://github.com/microsoft/llava-med
    - CheXagent-2-3b: MIT. https://huggingface.co/StanfordAIMI/CheXagent-2-3b
- **What is valid.** Use synthetic data to test the verifier: more fictional cases, adversarial wordings, and descriptions of the illustration that the verifier must catch (for example "your lungs will look like this"). LoRA fine-tuning of Qwen3-4B on free Colab is realistic (Unsloth notebooks) if you later want the model to follow the marker format better. https://unsloth.ai/docs/models/tutorials/qwen3-how-to-run-and-fine-tune.md
- **Transparency for synthetic images.** EU AI Act Art. 50(2) requires providers of systems that generate synthetic images to mark the outputs in a machine-readable format. https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-50
  - Article 50 applies from 2 August 2026. Under the Digital Omnibus (published July 2026), generative systems placed on the market before that date have until 2 December 2026 to meet 50(2). https://www.orrick.com/en/Insights/2026/07/EU-AI-Act-Update-Digital-Omnibus-Finalizes-8-Compliance-Changes
  - Whether a 3D illustration that is not photorealistic counts is a judgement call; marking it costs nothing.
  - The GLB stores the label in `asset.extras.label`.
  - Every export has the burned-in label.

## 7. Compute (no NVIDIA GPU)

- **The laptop is enough for everything implemented here.**
  - The app and viewer run in a browser.
  - TotalSegmentator `--fast` runs on CPU.
  - `qwen3:4b` in Ollama is a 2.5 GB download. https://registry.ollama.ai/library/qwen3:4b
- **Colab.**
  - Free notebooks run at most 12 hours. GPU type and limits vary and are not published.
  - The education offer is US-only and closed to new sign-ups.
  - https://research.google.com/colaboratory/faq.html
- **Kaggle.** Free GPU notebooks exist. Check the current weekly quota on https://www.kaggle.com/docs/notebooks (the page could not be read automatically).
- **UBB HPC.**
  - Free for BBU researchers and students, only from a BBU IP address. Its GPUs are old K40X cards. https://research.ubbcluj.ro/infrastructure/center-for-high-performance-computing-of-babes-bolyai-university/
  - To apply, email the hand-signed form to hpc@cs.ubbcluj.ro. https://hpc.cs.ubbcluj.ro/new-user-form/
- **Azure for Students.** $100 for 12 months, no card needed. https://learn.microsoft.com/en-us/azure/education-hub/about-azure-for-students
  - Student subscriptions "aren't eligible for limit or quota increases" (Microsoft Q&A answer). So do not count on GPU VMs there. https://learn.microsoft.com/en-us/answers/questions/1352279/using-gpu-compute-resources-in-a-student-account
- **The 1 TB external drive.**
  - Use it for CT downloads, model weights and backups.
  - Keep the git repo, the venv and Docker on the internal SSD. Many small files are slow on a USB drive.
  - WSL cannot `wsl --mount` USB drives, so the drive is reached through the slower `/mnt/<letter>`. https://learn.microsoft.com/en-us/windows/wsl/wsl2-mount-disk , https://learn.microsoft.com/en-us/windows/wsl/filesystems
  - Keep the repo pushed to GitHub as well: one external drive is not a backup.

## 8. Not verified

- Whether OsiriX Lite can export STL or movies, and what "Demo" means for its 3D tools.
- An explicit OsiriX or Horos term about screenshots in a thesis or web app.
- Kaggle's current GPU quota.
- Last-commit dates of the X-ray-to-CT repositories; the XctDiff and AXON repositories could not be opened.
- Whether any text-to-CXR model is validated for "emphysema" or "smoker" prompts (none documents it).
- The `masks` route of `build_glb.py` on a real TotalSegmentator output. It was tested only on a synthetic NIfTI, because this sandbox cannot download a CT.
