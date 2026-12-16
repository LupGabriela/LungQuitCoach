# 3D lung illustration: evidence behind the stages (version 2, Dec 2026)

The 3D lung is still an **illustration, not a prediction**. Version 2 replaces the
artistic stages ("mild / moderate / severe", 1 stage per 5 years) with the Fleischner
grades of centrilobular emphysema, and takes every number from a published source.
Code: `app/visual/lung_stage.py`. Tests: `tests/test_visual.py`.

## 1. Scale

| Grade | Fleischner name | What it looks like on CT | Shown to users as |
|---|---|---|---|
| 0 | absent | no emphysema | no visible damage |
| 1 | trace | a few small lucencies | very slight |
| 2 | mild | scattered lucencies, about 0.5 % of the upper lung zone | slight |
| 3 | moderate | many lucencies, more than 5 % of the upper zone | moderate |
| 4 | confluent | lucencies merge; no extensive hyperexpansion | large merged areas |
| 5 | advanced destructive | lobular hyperexpansion, distorted architecture | advanced |

Smoking-related centrilobular emphysema is usually worse in the upper zones.
Source: Lynch et al., Radiology 2015;277:192-205. Scores 0-5 as in Oh et al., Radiology 2022.

## 2. Starting grade

Median grade of the matching group of COPDGene smokers (4166 current and former smokers,
at least 10 pack-years; El Kaddouri et al., Radiology 2021;298:441-449, Table 2). The code
stores the table and computes the medians.

| Input | Group | n | Median grade | Share with trace or worse |
|---|---|---|---|---|
| spirometry, no obstruction, FEV1 >= 80 % | GOLD 0 | 2016 | 0 absent | 44 % |
| spirometry, no obstruction, FEV1 < 80 % | PRISm | 495 | 1 trace | 50 % |
| spirometry GOLD 1 | GOLD 1 | 385 | 2 mild | 77 % |
| spirometry GOLD 2 | GOLD 2 | 798 | 2 mild | 82 % |
| spirometry GOLD 3 | GOLD 3 | 386 | 3 moderate | 93 % |
| spirometry GOLD 4 | GOLD 4 | 86 | 4 confluent | 95 % |
| questionnaire, COPD reported | GOLD 1-4 | 1655 | 2 mild | 84 % |
| questionnaire, >= 10 pack-years | all | 4166 | 1 trace | 61 % |
| questionnaire, < 10 pack-years | outside the study | - | 0 absent (flagged) | - |

Note: spirometry and CT agree only loosely (44 % of smokers with
normal spirometry have visible emphysema). The median is a typical value for the group,
not a personal estimate. The API returns the whole distribution (`start_group_distribution`)
and a flag `within_evidence_range` (age 45-80 and at least 10 pack-years, the COPDGene inclusion
criteria; Regan et al. 2010). COPDGene enrolled only non-Hispanic white and African American smokers in
the US, so applying its numbers to Romanian users is an assumption to state as a limitation.

## 3. Pace

* 26 % of COPDGene smokers rose by at least one Fleischner grade in 5 years, mostly by one
  grade (Oh et al., Radiology 2022;304:672-679; graded by a deep-learning model). Read as
  0.26 grades per 5 years for the cohort (design choice).
* Continuing smokers progress 2x faster than quitters. The factor comes from FEV1 decline
  in the Lung Health Study (62 vs 31 mL/year), not from CT, because published CT
  comparisons are distorted: smoking inflammation makes the lung look denser on CT, which
  hides emphysema in current smokers.
* With 49 % current smokers in COPDGene: **continuing = 1 grade per 14.3 years,
  quitting = 1 grade per 28.7 years**.
* The grade never goes down (design choice; Fletcher & Peto 1977 show that lost lung
  function is not regained after quitting; they measured FEV1, not tissue).
* No "increase" picture: no source gives a faster CT pace for smoking more, and a picture
  identical to "continue" would read as "smoking more makes no difference".

**Consequence:** version 1 moved 1 stage (= 5/3 grades) every 5 years when smoking, about
5 times faster than the evidence (5/3 grades per 5 years vs 1 grade per 14.3 years = 4.8x).
With version 2, a typical continuing smoker gains about half a grade in 7 years, and a quitter
about a quarter. The picture changes slowly because emphysema changes slowly.

Because the two pictures differ only a little, the viewer also shows (since 16 Dec 2026):
* a note that a small difference does not mean smoking is harmless, that the risk numbers are
  the main result, and that about 1 in 4 COPDGene participants progressed in 5 years (Oh 2022);
* a warning when age or pack-years are outside the COPDGene range (`range_warning`);
* the Romanian quit line 0800 878 673 (listed by WHO; `docs/source-check/02_similar_apps.md`).

## 4. Still to do

* The 3D morph shapes are still the version-1 artistic shapes. Only their amount follows the
  grade (stage = grade x 3/5). Next: make the shapes show the grade features (upper-zone
  lucencies; hyperexpansion only at grade 5) and add an inside or CT-like slice view.
* Decide whether the illustration should show a longer horizon than 7 years (the risk
  numbers stop at 7 years).
* Ask a pulmonologist or radiologist to check the mapping and the pictures.

## Sources

1. Lynch DA, Austin JHM, Hogg JC, et al. CT-Definable Subtypes of Chronic Obstructive Pulmonary Disease: A Statement of the Fleischner Society. Radiology 2015;277(1):192-205. https://pmc.ncbi.nlm.nih.gov/articles/PMC4613878
2. El Kaddouri B, et al. Fleischner Society Visual Emphysema CT Patterns Help Predict Progression of Emphysema in Current and Former Smokers: Results from the COPDGene Study. Radiology 2021;298(2):441-449. https://pmc.ncbi.nlm.nih.gov/articles/PMC8824777
3. Oh AS, et al. Emphysema Progression at CT by Deep Learning Predicts Functional Impairment and Mortality: Results from the COPDGene Study. Radiology 2022;304(3):672-679. https://pmc.ncbi.nlm.nih.gov/articles/PMC9434819
4. Quantitative CT Evaluation of Emphysema Progression over 10 Years in the COPDGene Study. Radiology 2023;307(4):e222786. https://pmc.ncbi.nlm.nih.gov/articles/PMC10286952
5. Scanlon PD, et al. Smoking cessation and lung function in mild-to-moderate COPD: the Lung Health Study. Am J Respir Crit Care Med 2000;161(2):381-390.
6. Fletcher C, Peto R. The natural history of chronic airflow obstruction. BMJ 1977;1(6077):1645-1648. https://pmc.ncbi.nlm.nih.gov/articles/PMC1607732
7. COPDGene study of current vs former smokers on quantitative CT: current smokers had %LAA-950 about 3.5 points lower after adjustment. https://pmc.ncbi.nlm.nih.gov/articles/PMC4677600
8. Regan EA, Hokanson JE, Murphy JR, et al. Genetic Epidemiology of COPD (COPDGene) Study Design. COPD 2010;7(1):32-43. https://pmc.ncbi.nlm.nih.gov/articles/PMC2924193
