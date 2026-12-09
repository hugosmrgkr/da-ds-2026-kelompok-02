"""Gabungkan empat pertanyaan minuman berkafein menjadi estimasi volume (ml)."""
import re
from .survey_schema import text
from .survey_schema_v3 import add_issue

# Patokan yang tertulis pada pertanyaan 24; bukan kadar kafein (mg).
COFFEE_SERVING_ML = 200
TEA_SERVING_ML = 200
# Patokan estimasi tim: 1 saset seduhan energi = 200 ml.
ENERGY_SERVING_ML = 200
SERVING_FIELDS = ("coffee_servings", "tea_servings", "energy_servings")
# Pertanyaan 25 memakai daftar jenis dan total volume, dipisahkan koma.
_PACKAGED = re.compile(
    r"(?:kopi|teh(?:\s*/\s*cokelat)?|cokelat|(?:minuman\s+)?energi)\s+(\d+)\s*(?:ml)?",
    re.IGNORECASE,
)
_EXACT_SERVINGS = re.compile(r"(\d+)(?:[.,]0+)?(?:\s+(?:porsi|gelas|saset))?", re.IGNORECASE)


def parse_servings(value):
    raw = text(value)
    if raw is None:
        return None, "serving_count_missing"
    exact = _EXACT_SERVINGS.fullmatch(raw)
    if exact:
        return int(exact.group(1)), None
    # Kategori terbuka bukan jumlah yang terukur; jangan otomatis menjadi empat.
    if re.search(r"[>≥+]|\blebih\b", raw, re.I):
        return None, "serving_count_ambiguous"
    return None, "invalid_serving_count"


def parse_packaged_ml(value):
    """Kosong adalah skip opsional Q25, bukan observasi volume nol.

    Kode 0 internal menyatakan tidak ada tambahan volume yang dilaporkan;
    total tetap NA jika salah satu Q24 tidak lengkap/tidak dapat dikonversi.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return 0, None
    raw = text(value)
    if raw is None:
        return None, "packaged_volume_missing_marker"
    volumes = []
    for part in raw.split(","):
        match = _PACKAGED.fullmatch(part.strip())
        if not match:
            # Tolak seluruh komponen kemasan yang ambigu, bukan jumlah parsial.
            return None, "invalid_packaged_volume"
        volumes.append(int(match.group(1)))
    return sum(volumes), None


def caffeine_total_ml(number, raw, energy_serving_ml=ENERGY_SERVING_ML):
    """Return (estimasi total ml atau None, issues); energi default 200 ml/saset.

    None eksplisit hanya untuk reproduksi batch historis tanpa patokan energi.
    """
    if energy_serving_ml is not None and (type(energy_serving_ml) is not int or energy_serving_ml <= 0):
        raise ValueError("energy_serving_ml harus integer positif atau None")
    counts, issues = {}, []
    for field in SERVING_FIELDS:
        counts[field], code = parse_servings(raw[field])
        if code:
            add_issue(issues, number, field, code)
    packaged, code = parse_packaged_ml(raw["packaged_caffeine"])
    if code:
        add_issue(issues, number, "packaged_caffeine", code)
    energy = counts["energy_servings"]
    if energy is not None and energy > 0 and energy_serving_ml is None:
        add_issue(issues, number, "energy_servings", "energy_serving_ml_unconfirmed")
    if issues:
        return None, issues
    return (counts["coffee_servings"] * COFFEE_SERVING_ML
            + counts["tea_servings"] * TEA_SERVING_ML
            + energy * (energy_serving_ml or 0)
            + packaged), issues
