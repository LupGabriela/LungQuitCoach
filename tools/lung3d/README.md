# 3D lung illustration: building the model

The viewer (`app/static/viewer/`, opened at http://localhost:8000/viewer/) loads
`app/static/viewer/models/lungs.glb`. That file has two lung meshes with three
**illustrative** morph targets (`stage_mild`, `stage_moderate`, `stage_severe`) and a
simple airway tree. The API endpoint `POST /visual` decides which stage to show
(`app/visual/lung_stage.py`, thesis plan 8.5.2).

```bash
pip install -r requirements-3d.txt
```

## Option A: procedural lungs (default, already in the repository)

```bash
python -m tools.lung3d.build_glb --out app/static/viewer/models/lungs.glb
```

Made in code from simple shapes, so there is no download and no licence to track. It is
artistic, not anatomical data. Use it for development and as a fallback in the demo.

## Option B: a real lung shape from a public CT (recommended for the thesis)

1. Get one chest CT. LIDC-IDRI on TCIA is CC BY 3.0. Download one series, not the whole
   collection (about 125 GB). The notebook `ct_to_lung_glb.ipynb` does it with `tcia_utils`.
2. Segment the 5 lobes and the trachea with TotalSegmentator (code Apache-2.0; the `total`
   task is free to use):
   ```bash
   pip install TotalSegmentator==2.18.0
   TotalSegmentator -i <dicom_folder_or_ct.nii.gz> -o seg --fast --device cpu \
     --roi_subset lung_upper_lobe_left lung_lower_lobe_left lung_upper_lobe_right \
                  lung_middle_lobe_right lung_lower_lobe_right trachea
   ```
   `--fast` uses the 3 mm model. The TotalSegmentator README quotes about 70 s on CPU for a
   large CT with a fast multi-option command; the 3D Slicer extension page says about 1 minute in fast mode and
   40-50 minutes at full resolution without a GPU. So a CPU-only laptop is enough; Colab or
   Kaggle is optional.
3. Build the GLB (same morph targets as option A):
   ```bash
   python -m tools.lung3d.build_glb --source masks --masks-dir seg --out app/static/viewer/models/lungs.glb \
     --credit "Lung shape from LIDC-IDRI (TCIA, CC BY 3.0), segmented with TotalSegmentator."
   ```
4. Credit in the thesis and in the app: LIDC-IDRI with the citations listed on its TCIA
   page (https://wiki.cancerimagingarchive.net/x/rgAe), TotalSegmentator (Wasserthal et al.,
   Radiology: Artificial Intelligence 2023, doi:10.1148/ryai.230024) and nnU-Net, as the
   TotalSegmentator README asks.

Tested here: the `masks` route on a synthetic NIfTI (orientation checked: the right lung
ends up on the patient's right). Not tested here: a real TotalSegmentator output, because
this sandbox cannot download a CT. Run the notebook once and look at the result.

## Option C: BodyParts3D meshes (CC BY 4.0)

```bash
python -m tools.lung3d.build_glb --source obj --obj right_lung.obj left_lung.obj --out lungs_bp3d.glb
```

The OBJ route assumes millimetres and Y-up; check the result in the viewer. Credit text:
"BodyParts3D, © The Database Center for Life Science licensed under CC Attribution 4.0
International".

## Figures and slides

```bash
uvicorn app.main:app                       # terminal 1
pip install playwright && python -m playwright install chromium
python -m tools.lung3d.export_frames --out figures/lung3d    # terminal 2
```

This writes PNGs for each scenario at years 0, 3, 5, 7, plus "compare" frames. The viewer
also has "Save image" and "Record slideshow" (a WebM video, years 0 to 7 in 8 seconds).
Every export has the burned-in label "ILLUSTRATION - NOT A PREDICTION".

## What the morph targets mean

Artistic choices, loosely based on textbook signs of emphysema: slight over-inflation, a
lower and flatter diaphragm, and bulges in the upper part of the lung (smoking-related
centrilobular emphysema is usually worse in the upper zones). They are not measurements,
and the colour change in the viewer is a design choice, not a tissue colour.
