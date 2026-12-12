import pytest

from backend.app.bp_reference import bp_reference


@pytest.mark.parametrize("sbp,dbp,age,label", [
    (119.5, 79.5, 18, "Optimal"), (120, 79, 18, "Normal"), (119, 80, 18, "Normal"),
    (129.5, 84.5, 18, "Normal"), (130, 84, 18, "Normal tinggi"), (129, 85, 18, "Normal tinggi"),
    (140, 89, 18, "Hipertensi derajat 1"), (139, 90, 18, "Hipertensi derajat 1"),
    (160, 89, 18, "Hipertensi derajat 2"), (150, 100, 18, "Hipertensi derajat 2"),
    (180, 85, 18, "Hipertensi derajat 3"), (150, 110, 18, "Hipertensi derajat 3"),
    (130, 85, 17, "Tidak dikategorikan (<18 tahun)"), (130, 85, None, "Umur belum tersedia"),
    (130, 85, float("nan"), "Umur belum tersedia"), (100, 110, 18, "Nilai tidak valid"),
    (110, 0, 18, "Nilai tidak valid"), (float("inf"), 85, 18, "Nilai tidak valid"),
])
def test_notebook_categories(sbp, dbp, age, label):
    assert bp_reference(sbp, dbp, age)["label"] == label


def test_flags_are_independent_and_require_an_adult_profile():
    assert bp_reference(160, 59.5, 25) == {
        "label": "Hipertensi derajat 2", "isolated_systolic": True, "low_value": True,
    }
    for age in (17, None):
        result = bp_reference(160, 59.5, age)
        assert not result["low_value"] and not result["isolated_systolic"]
