"""Pydantic models for the API. The questionnaire asks for the PLCOm2012 inputs
(Tammemägi et al. 2013, Table 2)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Race = Literal["white", "black", "hispanic", "asian",
               "american_indian_alaska_native", "native_hawaiian_pacific_islander"]


class Spirometry(BaseModel):
    """Optional lung-function test, used ONLY for the starting stage of the 3D
    illustration (never for the risk number)."""
    fev1_fvc: float = Field(gt=0.2, lt=1.0, description="post-bronchodilator FEV1/FVC ratio")
    fev1_pct_predicted: float = Field(gt=5, lt=160, description="FEV1, % of predicted")


class Questionnaire(BaseModel):
    # NaN / Infinity would otherwise pass the range checks or crash the 422 reply
    model_config = ConfigDict(allow_inf_nan=False)

    age: float = Field(ge=18, le=100)
    race: Race = "white"
    education: int = Field(ge=1, le=6, description="1=<high school ... 6=postgraduate")
    bmi: float = Field(gt=10, lt=80)
    copd: bool = False
    personal_cancer_history: bool = False
    family_history_lung_cancer: bool = False
    smoking_status: Literal["current", "former"]
    cigs_per_day: float = Field(ge=1, le=100)
    smoking_years: float = Field(ge=0, le=90)
    quit_years: float = Field(default=0, ge=0, le=90)
    language: Literal["en", "ro"] = "en"
    spirometry: Spirometry | None = None

    @model_validator(mode="after")
    def _check(self) -> "Questionnaire":
        if self.smoking_status == "current" and self.quit_years != 0:
            raise ValueError("current smokers must have quit_years = 0")
        if self.smoking_years + self.quit_years > self.age:
            raise ValueError("years smoked plus years since quitting cannot exceed age")
        return self


# Output names of the TorchXRayVision DenseNet-121 "all" model. Only these may
# reach the explanation: finding names are pasted into the text after the
# verifier has run, so free text here would bypass the verifier.
XrayLabel = Literal["Atelectasis", "Cardiomegaly", "Consolidation", "Edema", "Effusion",
                    "Emphysema", "Enlarged Cardiomediastinum", "Fibrosis", "Fracture", "Hernia",
                    "Infiltration", "Lung Lesion", "Lung Opacity", "Mass", "Nodule",
                    "Pleural_Thickening", "Pneumonia", "Pneumothorax"]
# Cancer-related labels are never named to a lay reader: the model is not validated for
# finding lung cancer, and a false "Nodule" in a lung-cancer app causes needless alarm.
# "The model did not flag a mass" would be false reassurance, so they are not named as
# absent either. Flagged ones only set doctor_check.
NOT_NAMED = frozenset({"Mass", "Nodule", "Lung Lesion"})


class XrayInfo(BaseModel):
    provided: bool = False
    flagged: list[XrayLabel] = []
    not_flagged: list[XrayLabel] = []
    # a score at or near the threshold, possibly of a label that is not named (app/imaging/xray.py)
    doctor_check: bool = False


class ExplainRequest(BaseModel):
    questionnaire: Questionnaire
    xray: XrayInfo | None = None


class Explanation(BaseModel):
    text: str
    source: Literal["llm", "template"]
    attempts: int
    violations: list[str] = []
