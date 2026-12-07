"""Preprocessing kepatuhan minum obat (soal 26): hanya dua kategori, Ya / Tidak."""
import pandas as pd
import pytest

from backend.app.pipeline import parse_days
from backend.app.survey_schema import (
    DAILY_FIELDS, parse_value, MEDICATION_YES, MEDICATION_NO, MEDICATION_SYNTHETIC,
)

MED = next(f for f in DAILY_FIELDS if f["technical"] == "medication")


@pytest.mark.parametrize("raw", ["Ya", "ya", " YA "])
def test_ya(raw):
    assert parse_value(raw, MED, synthetic=False) == (MEDICATION_YES, None)


@pytest.mark.parametrize("raw", [
    "Tidak", "tidak", " Tidak ",
    "Saya tidak menggunakan obat tekanan darah", "saya tidak menggunakan obat tekanan darah ",
])
def test_tidak_dan_bukan_pengguna_menjadi_tidak(raw):
    assert parse_value(raw, MED, synthetic=False) == (MEDICATION_NO, None)


@pytest.mark.parametrize("raw", ["", "nan", None])
def test_kosong_tetap_na(raw):
    assert parse_value(raw, MED, synthetic=False) == (None, None)


@pytest.mark.parametrize("raw", ["kadang", "sebagian", "1", "mungkin"])
def test_jawaban_tak_dikenal_tidak_ditebak(raw):
    assert parse_value(raw, MED, synthetic=False) == (None, "invalid_category")


@pytest.mark.parametrize("raw", MEDICATION_SYNTHETIC)
def test_sintetis_tetap_tiga_label_asli(raw):
    assert parse_value(raw, MED, synthetic=True) == (raw, None)


def test_data_aktual_hanya_dua_kategori_lewat_pipeline():
    profiles = pd.read_csv("data/sample/Data_Responden_Sintetis.csv", dtype=str, keep_default_na=False)
    daily = pd.read_csv("data/sample/Data_Harian_Sintetis.csv", dtype=str, keep_default_na=False)
    col = next(c for c in daily.columns if c.startswith("26."))
    pattern = ["Ya", "Tidak", "Saya tidak menggunakan obat tekanan darah", "ya"]
    daily[col] = (pattern * (len(daily) // len(pattern) + 1))[: len(daily)]
    ids = set(profiles[profiles.columns[1]])
    days, _, _ = parse_days(daily, ids, synthetic=False)
    assert {d["medication"] for d in days} == {MEDICATION_YES, MEDICATION_NO}
