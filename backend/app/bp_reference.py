"""Blood-pressure reference categories from the final research notebook."""

from bisect import bisect_right
from math import isfinite
from typing import TypedDict


LABELS = ("Optimal", "Normal", "Normal tinggi", "Hipertensi derajat 1",
          "Hipertensi derajat 2", "Hipertensi derajat 3")
SBP_LIMITS = (120, 130, 140, 160, 180)
DBP_LIMITS = (80, 85, 90, 100, 110)


class BPReference(TypedDict):
    label: str
    isolated_systolic: bool
    low_value: bool


def bp_reference(sbp: float, dbp: float, age: float | None) -> BPReference:
    result: BPReference = {"label": "Umur belum tersedia", "isolated_systolic": False, "low_value": False}
    if age is None or not isfinite(age):
        return result
    if age < 18:
        result["label"] = "Tidak dikategorikan (<18 tahun)"
        return result
    if not (isfinite(sbp) and isfinite(dbp) and sbp > dbp > 0):
        result["label"] = "Nilai tidak valid"
        return result
    level = max(bisect_right(SBP_LIMITS, sbp), bisect_right(DBP_LIMITS, dbp))
    return {"label": LABELS[level], "isolated_systolic": sbp >= 140 and dbp < 90,
            "low_value": sbp < 90 or dbp < 60}
