"""CP2 field contracts. Index refers to the original, verified survey header order.

Categories describe this questionnaire/fixture contract, not clinical definitions.
Free-text answers are retained only where the questionnaire permits them.
"""
import os
import re
from datetime import datetime, date


FRUIT_NO = "Tidak"
FRUIT_YES = "Ya"

# Kontrak label sintetis lama dipertahankan untuk variabel selain status merokok.
FRUIT_SYNTHETIC = ["Tidak mengonsumsi buah", "1 porsi", "2 porsi", "3 porsi atau lebih"]

# Label hasil preprocessing data aktual. Semua variabel konsumsi biner memakai Ya/Tidak.
SALTY_NO = "Tidak"
SALTY_YES = "Ya"
SALTY_SYNTHETIC = ["Tidak sama sekali", "1 kali", "2 kali", "3 kali atau lebih"]

VEGETABLE_NO = "Tidak"
VEGETABLE_YES = "Ya"
VEGETABLE_SYNTHETIC = ["Tidak mengonsumsi sayur", "1 porsi", "2 porsi", "3 porsi atau lebih"]

CAFFEINE_NO = "Tidak"
CAFFEINE_YES = "Ya"
CAFFEINE_SYNTHETIC = ["Tidak mengonsumsi", "1 gelas", "2 gelas", "3 gelas atau lebih"]

SMOKED_NO = "Tidak"
SMOKED_YES = "Ya"
# Label sumber lama tetap diterima, tetapi hasil preprocessing hanya Ya/Tidak.
SMOKED_SYNTHETIC = [SMOKED_YES, SMOKED_NO, "Tidak berlaku karena saya tidak merokok"]

# Pemetaan status merokok untuk data aktual dan sintetis.
_SMOKED_BINARY_MAP = {
    "ya": SMOKED_YES,
    "tidak": SMOKED_NO,
    "tidak berlaku karena saya tidak merokok": SMOKED_NO,
}

MEDICATION_NO = "Tidak"
MEDICATION_YES = "Ya"
MEDICATION_NOT_USER = "Saya tidak menggunakan obat tekanan darah"
MEDICATION_SYNTHETIC = ["Ya", "Tidak", MEDICATION_NOT_USER]

SITTING_SYNTHETIC = ["Kurang dari 4 jam", "4–7 jam", "8–10 jam", "Lebih dari 10 jam"]
SITTING_ACTUAL = ["<4 jam", "4–7 jam", "8–10 jam", ">10 jam"]

_NUMBER_WORDS = ("satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "delapan", "sembilan", "sepuluh")


def field(
    technical,
    kind="text",
    unit="—",
    bounds=None,
    categories=(),
    max_length=None,
    note=""
):
    return dict(
        technical=technical,
        kind=kind,
        unit=unit,
        bounds=bounds,
        categories=list(categories),
        max_length=max_length,
        note=note
    )


YES_NO = ["Ya", "Tidak"]

CONDITION_NAMES = [
    "diagnosed_bp",
    "bp_medication",
    "diabetes",
    "kidney",
    "cholesterol",
    "heart",
    "stroke",
    "mother_bp",
    "father_bp",
    "family_diabetes",
    "family_heart"
]

CONTEXT = [
    "Berolahraga",
    "Tidak ada kegiatan di atas",
    "Minum kopi, teh, atau minuman berkafein",
    "Merokok"
]

ACTIVITIES = [
    "Tidak melakukan aktivitas fisik atau olahraga hari ini",
    "Jalan kaki untuk pergi bekerja, sekolah, berbelanja, atau keperluan lain",
    "Pekerjaan fisik, seperti bertani, mengangkat barang, atau pekerjaan lapangan",
    "Latihan kekuatan atau angkat beban",
    "Pekerjaan rumah atau berkebun, seperti menyapu, mengepel, atau mencangkul",
    "Jalan kaki untuk olahraga",
    "Jogging atau lari",
    "Senam atau aerobik",
    "Olahraga permainan, seperti bulu tangkis, sepak bola, atau bola voli",
    "Bersepeda",
    "Aktivitas lainnya"
]


# ============================================================
# PROFILE FIELDS
# ============================================================

PROFILE_FIELDS = [
    field(
        "submitted_at",
        "timestamp",
        note="Metadata audit; bukan tanggal pengamatan; tidak dimuat ke dimensi."
    ),
    field(
        "respondent_id",
        "id",
        max_length=40,
        note="Wajib; tidak membuat ID otomatis atau mengubah digit ID."
    ),
    field(
        "direct_identity",
        "excluded",
        note="Nama tidak dimuat, tidak disalin ke laporan atau dataset analitik."
    ),
    field(
        "age",
        "integer",
        "tahun",
        [0, 120],
        note="Rentang teknis; kriteria inklusi penelitian belum final."
    ),
    field(
        "gender",
        "category",
        categories=["Laki-laki", "Perempuan"],
        max_length=35
    ),
    field(
        "province",
        max_length=100,
        note="Teks lokasi; belum ada registry wilayah untuk verifikasi geografis."
    ),
    field(
        "city",
        max_length=100,
        note="Kabupaten/kota, bukan kecamatan; ejaan tidak ditebak."
    ),
    field(
        "occupation",
        max_length=220,
        note="Pilihan/teks lain dari formulir; dipertahankan, bukan enum tebakan."
    ),
    field(
        "education",
        max_length=150,
        note="Pilihan/teks lain dari formulir; dipertahankan."
    ),
    *[
        field(
            name,
            "category",
            categories=YES_NO,
            note="Disimpan sebagai kunci conditions_json; kosong bukan Tidak."
        )
        for name in CONDITION_NAMES
    ],
    field("height_cm", "number", "cm", [80, 250]),
    field("weight_kg", "number", "kg", [15, 300]),
    field(
        "usual_activity",
        note="Multi-pilihan utuh; jangan split koma karena label juga mengandung koma."
    ),
    field("active_days_week", "integer", "hari/minggu", [0, 7]),
]


# ============================================================
# DAILY FIELDS
# ============================================================

DAILY_FIELDS = [
    field(
        "submitted_at",
        "timestamp",
        note="Metadata audit saja; tidak menggantikan tanggal pengamatan."
    ),
    field(
        "respondent_id",
        "id",
        max_length=40,
        note="Wajib cocok dengan profil diterima."
    ),
    field(
        "date",
        "date",
        note="Tanggal ISO atau DD/MM/YYYY eksplisit; pasangan ID-tanggal unik."
    ),
]


for prefix in ("morning", "evening"):
    DAILY_FIELDS.extend([
        field(
            prefix + "_time",
            "time",
            "HH:MM[:SS]",
            note="Waktu lokal pengukuran; tidak disamakan dengan durasi."
        ),
        field(prefix + "_sbp1", "number", "mmHg", [60, 260]),
        field(prefix + "_dbp1", "number", "mmHg", [35, 170]),
        field(prefix + "_sbp2", "number", "mmHg", [60, 260]),
        field(prefix + "_dbp2", "number", "mmHg", [35, 170]),
        field(
            prefix + "_context",
            "open_category",
            categories=CONTEXT,
            max_length=220
        ),
    ])


DAILY_FIELDS.extend([
    field("activity_type", "open_category", categories=ACTIVITIES),

    field("activity_minutes", "integer", "menit", [0, 1440]),

    field("heavy_minutes", "integer", "menit", [0, 1440]),

    field(
        "sitting",
        "sitting",
        categories=SITTING_ACTUAL,
        max_length=90,
        note=(
            "Data aktual memakai label ringkas: <4 jam, 4–7 jam, 8–10 jam, >10 jam. "
            "Kategori sumber yang berbentuk kalimat dipetakan tanpa mengubah batas rentangnya. "
            "Label asli tetap dipertahankan untuk data sintetis."
        )
    ),

    field(
        "sleep_hours",
        "sleep",
        "jam",
        [0, 18],
        note="Disimpan dalam JAM desimal. Data aktual: angka tanpa satuan = jam (sesuai bunyi pertanyaan), '7 jam', '7,5 jam', '420 menit' dan '7 jam 30 menit' dikonversi ke jam. HH:MM tetap NA (ambigu)."
    ),

    field(
        "salty_food",
        "binary_salty",
        categories=[SALTY_NO, SALTY_YES],
        max_length=90,
        note=(
            "Data AKTUAL: soal 21 menggabungkan makanan asin ATAU olahan, sehingga "
            "jawaban frekuensi disederhanakan menjadi Ya/Tidak. 'Tidak sama sekali' = Tidak; "
            "1 kali, 2 kali, dan 3 kali atau lebih = Ya. Jawaban kosong tetap missing."
        )
    ),

    field(
        "fruit",
        "binary_fruit",
        categories=[FRUIT_NO, FRUIT_YES],
        max_length=90,
        note=(
            "Data AKTUAL: konsumsi buah disederhanakan menjadi Ya/Tidak. "
            "Jawaban porsi positif atau 'Makan Buah' = Ya; jawaban negatif atau 0 = Tidak. "
            "Jawaban kosong atau penanda kosong tetap missing, bukan Tidak."
        )
    ),

    field(
        "vegetable",
        "binary_vegetable",
        categories=[VEGETABLE_NO, VEGETABLE_YES],
        max_length=90,
        note=(
            "Data AKTUAL: 'Tidak mengonsumsi sayur' = Tidak; semua pilihan porsi positif = Ya. "
            "Jawaban kosong tetap missing. Kontrak kategori asli dipertahankan untuk data sintetis."
        )
    ),

    field(
        "caffeine",
        "binary_caffeine",
        categories=[CAFFEINE_NO, CAFFEINE_YES],
        max_length=90,
        note=(
            "Data AKTUAL: 'Tidak mengonsumsi' = Tidak; semua pilihan jumlah gelas positif = Ya. "
            "Variabel ini mengikuti jawaban kuesioner dan tidak mengukur kadar kafein. "
            "Jawaban kosong tetap missing. Kontrak asli dipertahankan untuk data sintetis."
        )
    ),

    field(
        "smoked",
        "binary_smoked",
        categories=[SMOKED_NO, SMOKED_YES],
        max_length=110,
        note=(
            "Data aktual dan sintetis: 'Ya' = Ya; 'Tidak' dan "
            "'Tidak berlaku karena saya tidak merokok' = Tidak. "
            "Jawaban kosong tetap missing; hasil valid hanya Ya/Tidak."
        )
    ),

    field(
        "smoke_count",
        "integer",
        "kali/hari (sesuai pertanyaan, bukan otomatis batang)",
        [0, 100],
        note="Kosong tetap NA, termasuk tidak berlaku; tidak diisi nol otomatis."
    ),

    field(
        "medication",
        "binary_medication",
        categories=[MEDICATION_NO, MEDICATION_YES],
        max_length=180,
        note=(
            "Data AKTUAL: kepatuhan minum obat hari ini disederhanakan menjadi Ya/Tidak. "
            "'Ya' = Ya; 'Tidak' dan 'Saya tidak menggunakan obat tekanan darah' = Tidak. "
            "Jawaban kosong tetap missing. Kontrak tiga label asli dipertahankan untuk data sintetis."
        )
    ),

    field(
        "stress",
        "stress",
        "skor",
        [1, 5],
        note="Terima integer 1–5 atau label persis formulir."
    ),
])


# ============================================================
# TEXT NORMALIZATION
# ============================================================

def text(value):
    if value is None:
        return None

    s = str(value).strip()

    return (
        None
        if s.casefold() in ("", "nan", "none", "nat", "<na>")
        else s
    )


def parse_multi_select(value, options, aliases=None):
    """Parse comma-joined Google Forms selections without splitting commas
    that are part of an option label.
    """
    s = re.sub(r"\s+", " ", text(value) or "")
    aliases = aliases or {}
    candidates = sorted(set(options) | set(aliases), key=len, reverse=True)

    def walk(position):
        for option in candidates:
            if not s.startswith(option, position):
                continue
            end = position + len(option)
            canonical = aliases.get(option, option)
            if end == len(s):
                return [canonical]
            if s.startswith(", ", end):
                remainder = walk(end + 2)
                if remainder is not None:
                    return [canonical, *remainder]
        return None

    return walk(0)


# ============================================================
# DURATION PARSER
# ============================================================

_NUM = r"\d+(?:[.,]\d+)?"

_MIN_UNIT = r"(?:menit|mnt|min)"

_RE_MINUTES = re.compile(
    r"(-?" + _NUM + r")\s*(?:(" + _MIN_UNIT + r")|(jam))?",
    re.I
)

_RE_HOUR_MINUTE = re.compile(
    r"(\d+)\s*jam\s*(\d{1,2})\s*" + _MIN_UNIT + r"?",
    re.I
)


def _to_float(token):
    return float(token.replace(",", "."))


def parse_duration_minutes(s):
    """Durasi dalam menit dari teks, atau None bila tidak dikenali.

    Format yang diterima:
    - 90
    - 90 menit
    - 90 mnt
    - 90 min
    - 1 jam
    - 1,5 jam
    - 1.5 jam
    - 1 jam 30 menit

    Satuan jam harus ditulis eksplisit.
    Angka tanpa satuan tetap dianggap menit (kontrak pertanyaan).
    """

    s = text(s)

    if s is None:
        return None

    # Format gabungan: 1 jam 30 menit
    compound = _RE_HOUR_MINUTE.fullmatch(s)

    if compound:
        hours = int(compound.group(1))
        minutes = int(compound.group(2))

        if minutes >= 60:
            return None

        return float(hours * 60 + minutes)

    # Format tunggal: 90 menit, 90 mnt, 90 min, 1 jam, 1,5 jam
    match = _RE_MINUTES.fullmatch(s)

    if not match:
        return None

    n = _to_float(match.group(1))

    # Group 3 menunjukkan satuan jam.
    if match.group(3):
        return round(n * 60, 6)

    return n


# ============================================================
# NUMERIC PARSER
# ============================================================

def parse_numeric(value, unit=None, bounds=None, integer=False):
    """Mengubah input menjadi nilai numerik.

    Untuk unit menit, gunakan parse_duration_minutes terlebih dahulu
    agar semua format satuan durasi yang didukung dapat diproses.
    """

    s = text(value)

    if s is None:
        return None

    # PERBAIKAN:
    # Durasi diproses sebelum regex numerik umum.
    # Dengan demikian, format jam, menit, mnt, dan min tidak tertolak
    # oleh validasi regex umum.
    if unit == "menit":

        n = parse_duration_minutes(s)

        if n is None:
            return None

    else:

        suffix = {
            "tahun": "tahun",
            "cm": "cm",
            "kg": "kg",
            "hari/minggu": "hari"
        }.get(unit)

        pattern = (
            r"(-?\d+(?:[.,]\d+)?)"
            + (r"\s*(?:" + suffix + r")?" if suffix else "")
        )

        match = re.fullmatch(pattern, s, re.I)

        if not match:
            return None

        n = float(match.group(1).replace(",", "."))

    # Validasi batas nilai
    if bounds and not bounds[0] <= n <= bounds[1]:
        return None

    # Validasi bilangan bulat
    if integer and not n.is_integer():
        return None

    return int(n) if integer else n


# ============================================================
# SLEEP DURATION PARSER
# ============================================================

# Durasi tidur data AKTUAL (keputusan tim, 27 Nov 2026): durasi distandarkan ke JAM desimal.
# - Bentuk berunit eksplisit (7 jam, 7,5 jam, 7 jam 30 menit, 420 menit) selalu dikonversi.
# - Angka tanpa satuan dibaca JAM karena pertanyaan 20 berbunyi "Berapa jam Anda tidur".
# - HH:MM dan teks lain tetap NA + sleep_semantics_unconfirmed (tidak ditebak).
# Perilaku lama (semua NA) dapat dipulihkan dengan TOBA_SLEEP_EXPLICIT_UNITS=0 dan/atau
# TOBA_SLEEP_BARE_NUMERIC_IS_HOURS=0.

SLEEP_FLAG = "TOBA_SLEEP_EXPLICIT_UNITS"
SLEEP_BARE_FLAG = "TOBA_SLEEP_BARE_NUMERIC_IS_HOURS"

_RE_SLEEP_HOURS = re.compile(
    r"(" + _NUM + r")\s*jam",
    re.I
)

_RE_SLEEP_MINUTES = re.compile(
    r"(" + _NUM + r")\s*" + _MIN_UNIT,
    re.I
)


def sleep_explicit_enabled():
    return os.environ.get(SLEEP_FLAG, "").strip() != "0"


def sleep_bare_numeric_hours_enabled():
    """Angka tanpa satuan = jam (default aktif); set ke 0 untuk mematikan."""
    return os.environ.get(SLEEP_BARE_FLAG, "").strip() != "0"


def parse_sleep_explicit(s):
    """Return (matched, hours).

    matched=False berarti tidak ada satuan eksplisit yang dikenali.
    """

    s = text(s)

    if s is None:
        return False, None

    # Format gabungan: 7 jam 30 menit
    compound = _RE_HOUR_MINUTE.fullmatch(s)

    if compound:
        hours = int(compound.group(1))
        minutes = int(compound.group(2))

        if minutes >= 60:
            return True, None

        return True, hours + minutes / 60

    # Format jam: 7 jam atau 7,5 jam
    match = _RE_SLEEP_HOURS.fullmatch(s)

    if match:
        return True, _to_float(match.group(1))

    # Format menit: 420 menit, 420 mnt, 420 min
    match = _RE_SLEEP_MINUTES.fullmatch(s)

    if match:
        return True, _to_float(match.group(1)) / 60

    return False, None


# ============================================================
# FRUIT BINARY PARSER
# ============================================================

def parse_fruit_binary(value):
    """
    Mengelompokkan konsumsi buah menjadi Ya/Tidak.

    Ya:
        - 1 porsi, 2 porsi, 3 porsi atau lebih
        - Makan Buah
        - Ya

    Tidak:
        - Tidak mengonsumsi buah
        - 0 porsi
        - Tidak Makan Buah (label lama)
        - Tidak

    Missing:
        - Jawaban kosong
        - Tanda strip (-, –, —, _)

    Jawaban yang tidak dikenali tidak ditebak.
    """

    s = text(value)

    # Kosong tetap missing
    if s is None:
        return None, None

    n = re.sub(r"\s+", " ", s.casefold()).strip(" .")

    # Tanda kosong tetap missing
    if re.fullmatch(r"[-\u2013\u2014_]+", n):
        return None, None

    # Jawaban positif secara eksplisit
    if re.fullmatch(r"(sudah )?makan( buah)?|ya", n):
        return FRUIT_YES, None

    # Deteksi jawaban negatif
    negative = bool(
        re.search(
            r"\b(tidak|tdk|tak|ga|gak|nggak|belum|nol)\b",
            n
        )
    )

    # Deteksi angka
    number = re.search(r"-?\d+(?:[.,]\d+)?", n)

    positive = (
        float(number.group().replace(",", ".")) > 0
        if number
        else bool(
            re.search(
                r"\b(" + "|".join(_NUMBER_WORDS) + r")\b",
                n
            )
        )
    )

    zero = (
        bool(number)
        and float(number.group().replace(",", ".")) == 0
    )

    # Jawaban bertentangan tidak boleh ditebak
    if negative and positive:
        return None, "invalid_category"

    if negative or zero:
        return FRUIT_NO, None

    if positive:
        return FRUIT_YES, None

    # Jawaban tidak dikenal perlu diperiksa
    return None, "invalid_category"


def _category_key(value):
    """Normalisasi ringan untuk pencocokan label kategori; bukan inferensi bebas."""
    s = text(value)
    return re.sub(r"\s+", " ", s).casefold().strip(" .") if s is not None else None


def _parse_mapped_binary(value, no_values, yes_values):
    """Petakan label yang dikenal ke Tidak/Ya; nilai kosong tetap None."""
    key = _category_key(value)
    if key is None:
        return None, None
    if key in no_values:
        return "Tidak", None
    if key in yes_values:
        return "Ya", None
    return None, "invalid_category"


def parse_salty_binary(value):
    """Soal 21: frekuensi makanan asin ATAU olahan disederhanakan menjadi Ya/Tidak."""
    return _parse_mapped_binary(
        value,
        no_values={"tidak sama sekali", "tidak", "tidak makan"},
        yes_values={"1 kali", "2 kali", "3 kali atau lebih", "ya", "makan"},
    )


def parse_vegetable_binary(value):
    """Soal sayuran: tidak mengonsumsi = Tidak; semua porsi positif = Ya."""
    return _parse_mapped_binary(
        value,
        no_values={"tidak mengonsumsi sayur", "tidak mengonsumsi sayuran", "tidak"},
        yes_values={"1 porsi", "2 porsi", "3 porsi atau lebih", "ya"},
    )


def parse_caffeine_binary(value):
    """Soal minuman berkafein: tidak mengonsumsi = Tidak; gelas positif = Ya."""
    return _parse_mapped_binary(
        value,
        no_values={"tidak mengonsumsi", "tidak"},
        yes_values={"1 gelas", "2 gelas", "3 gelas atau lebih", "ya"},
    )


def parse_smoked_binary(value):
    """Normalisasi status merokok aktual dan sintetis; nilai kosong tetap missing."""
    key = _category_key(value)
    if key is None:
        return None, None

    status = _SMOKED_BINARY_MAP.get(key)
    if status is None:
        return None, "invalid_category"

    return status, None


def parse_medication_binary(value):
    """Soal 26: kepatuhan minum obat disederhanakan menjadi Ya/Tidak.

    'Saya tidak menggunakan obat tekanan darah' dipetakan ke Tidak (mengikuti pola
    smoked). Ubah no_values di sini bila tim memutuskan lain
    (mis. None agar non-pengguna tidak ikut dihitung sebagai tidak patuh).
    """
    return _parse_mapped_binary(
        value,
        no_values={"tidak", _category_key(MEDICATION_NOT_USER)},
        yes_values={"ya"},
    )


def _binary_category_contract(kind):
    """(synthetic_labels, no_label, yes_label, parser) for a binary-coded daily field."""
    if kind == "binary_fruit":
        return FRUIT_SYNTHETIC, FRUIT_NO, FRUIT_YES, parse_fruit_binary
    if kind == "binary_salty":
        return SALTY_SYNTHETIC, SALTY_NO, SALTY_YES, parse_salty_binary
    if kind == "binary_vegetable":
        return VEGETABLE_SYNTHETIC, VEGETABLE_NO, VEGETABLE_YES, parse_vegetable_binary
    if kind == "binary_caffeine":
        return CAFFEINE_SYNTHETIC, CAFFEINE_NO, CAFFEINE_YES, parse_caffeine_binary
    if kind == "binary_smoked":
        return SMOKED_SYNTHETIC, SMOKED_NO, SMOKED_YES, parse_smoked_binary
    if kind == "binary_medication":
        return MEDICATION_SYNTHETIC, MEDICATION_NO, MEDICATION_YES, parse_medication_binary
    return None


def parse_value(value, spec, synthetic):
    """Return (clean_value, issue_code). No raw free-text values enter issue reports.

    `synthetic` has no default on purpose: a caller that forgets to pass it would otherwise risk
    silently applying the wrong contract. Binary fields keep the original multi-category labels
    for synthetic fixtures except smoking, which uses Ya/Tidak in both modes. Actual data
    uses the agreed Ya/Tidak mappings.
    Omitting it is now a TypeError at the call site instead of a silent mis-parse.
    """
    kind = spec["kind"]
    binary_contract = _binary_category_contract(kind)
    if binary_contract:
        synthetic_labels, _no_label, _yes_label, parser = binary_contract
        s = text(value)
        if spec["max_length"] and s is not None and len(s) > spec["max_length"]:
            return None, "text_too_long"
        # Status merokok selalu dinormalisasi, termasuk untuk fixture sintetis.
        if synthetic and kind != "binary_smoked":  # variabel lain: label asli
            canonical = {v.casefold(): v for v in synthetic_labels}.get(re.sub(r"\s+", " ", s or "").casefold())
            return (canonical, None) if canonical else (None, None if s is None else "invalid_category")
        return parser(value)
    s = text(value)

    if kind == "excluded":
        return None, None

    if s is None:
        return None, None

    # --------------------------------------------------------
    # MAX LENGTH
    # --------------------------------------------------------

    if spec["max_length"] and len(s) > spec["max_length"]:
        return None, "text_too_long"

    # --------------------------------------------------------
    # ID
    # --------------------------------------------------------

    if kind == "id" and any(
        character.isspace() or ord(character) < 32
        for character in s
    ):
        return None, "invalid_id_control_or_whitespace"

    # --------------------------------------------------------
    # NUMBER / INTEGER
    # --------------------------------------------------------

    if kind in ("number", "integer"):

        n = parse_numeric(
            s,
            spec["unit"],
            spec["bounds"],
            kind == "integer"
        )

        return (
            n,
            None if n is not None else "invalid_number_or_unit"
        )

    # --------------------------------------------------------
    # DATE / TIMESTAMP
    # --------------------------------------------------------

    if kind in ("date", "timestamp"):

        try:
            # Explicit formats prevent month/day guessing and reject Excel serials.
            if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[ T])", s):

                dt = datetime.fromisoformat(s)

            else:

                dt = next(
                    (
                        datetime.strptime(s, fmt)
                        for fmt in [
                            "%d/%m/%Y",
                            "%d/%m/%Y %H:%M:%S",
                            "%d/%m/%Y %H:%M"
                        ]
                        if _matches_date(s, fmt)
                    ),
                    None
                )

                if dt is None:
                    raise ValueError()

            return (
                dt.date() if kind == "date" else dt.isoformat(),
                None
            )

        except (ValueError, TypeError):
            return None, "invalid_date_or_timestamp"

    # --------------------------------------------------------
    # TIME
    # --------------------------------------------------------

    if kind == "time":
        out_fmt = "%H:%M:%S" if synthetic else "%H:%M"

        for fmt in ("%H:%M", "%H:%M:%S"):

            try:
                return (
                    datetime.strptime(s, fmt).strftime(out_fmt),
                    None
                )

            except ValueError:
                pass

        return None, "invalid_time"

    # --------------------------------------------------------
    # SLEEP
    # --------------------------------------------------------

    if kind == "sleep":

        # Data aktual
        if not synthetic:

            if sleep_explicit_enabled():

                matched, hours = parse_sleep_explicit(s)

                if matched:

                    if hours is not None and 0 <= hours <= 18:
                        return round(hours, 3), None

                    return None, "invalid_sleep_duration"

            if sleep_bare_numeric_hours_enabled() and re.fullmatch(_NUM, s):
                hours = _to_float(s)
                if 0 < hours < 1:  # mis. 0.3 / pecahan Excel: ambigu, tidak ditebak
                    return None, "sleep_semantics_unconfirmed"
                if 0 <= hours <= 18:
                    return round(hours, 3), None
                return None, "invalid_sleep_duration"

            return None, "sleep_semantics_unconfirmed"

        # Data sintetis
        if re.fullmatch(r"\d{1,2}:\d{2}", s):

            h, m = map(int, s.split(":"))

            duration = h + m / 60

            return (
                (round(duration, 3), None)
                if m < 60 and 0 <= duration <= 18
                else (None, "invalid_sleep_duration")
            )

        n = parse_numeric(s, bounds=[0, 18])

        if n is not None and 0 < n < 1:
            return None, "ambiguous_excel_sleep_fraction"

        return (
            n,
            None if n is not None else "invalid_sleep_duration"
        )

    # --------------------------------------------------------
    # SITTING DURATION CATEGORY
    # --------------------------------------------------------

    if kind == "sitting":
        normalized = re.sub(r"\s+", " ", s).casefold()
        if synthetic:
            canonical = {
                value.casefold(): value
                for value in SITTING_SYNTHETIC
            }.get(normalized)
            return (canonical, None) if canonical is not None else (None, "invalid_category")

        actual_aliases = {
            "kurang dari 4 jam": "<4 jam",
            "<4 jam": "<4 jam",
            "4–7 jam": "4–7 jam",
            "4-7 jam": "4–7 jam",
            "8–10 jam": "8–10 jam",
            "8-10 jam": "8–10 jam",
            "lebih dari 10 jam": ">10 jam",
            ">10 jam": ">10 jam",
        }
        canonical = actual_aliases.get(normalized)
        return (canonical, None) if canonical is not None else (None, "invalid_category")

    # --------------------------------------------------------
    # STRESS
    # --------------------------------------------------------

    if kind == "stress":

        labels = {
            "1 = sangat rendah": 1,
            "2 = rendah": 2,
            "3 = sedang": 3,
            "4 = tinggi": 4,
            "5 = sangat tinggi": 5
        }

        n = labels.get(s.casefold())

        if n is None:
            n = parse_numeric(
                s,
                bounds=[1, 5],
                integer=True
            )

        return (
            n,
            None if n is not None else "invalid_stress"
        )

    # --------------------------------------------------------
    # CATEGORY / OPEN CATEGORY
    # --------------------------------------------------------

    if kind in ("category", "open_category"):

        normalized = re.sub(r"\s+", " ", s)

        # Nilai "z" pada konteks sebelum pengukuran pagi adalah salah input,
        # bukan kategori jawaban. Untuk data aktual, ubah menjadi missing dan
        # catat sebagai issue agar baris responden tetap dipertahankan tanpa
        # menebak jawaban penggantinya. CSV mentah tidak diubah.
        if (
            not synthetic
            and spec["technical"] == "morning_context"
            and normalized.casefold() == "z"
        ):
            return None, "accidental_placeholder_removed"

        # Confirmed spacing-only variant in the current real Form Awal export.
        if not synthetic and spec["technical"] == "gender":
            normalized = re.sub(r"\s*-\s*", "-", normalized)

        # These real form fields allow multiple selections. Match complete
        # option labels because some labels contain commas themselves.
        if not synthetic and spec["technical"] in ("activity_type", "morning_context", "evening_context"):
            aliases = {}
            options = list(spec["categories"])
            if spec["technical"] == "activity_type":
                options.append("Pekerjaan rumah, seperti menyapu, mengepel, atau berkebun")
            if spec["technical"] in ("morning_context", "evening_context"):
                aliases["Tidak ada dari kegiatan di atas"] = "Tidak ada kegiatan di atas"
            parsed = parse_multi_select(normalized, options, aliases)
            if parsed is not None:
                return ", ".join(parsed), None

        # Known corrupted fixture labels only;
        # never infer this repair for actual data.
        if synthetic and spec["technical"] == "sitting":

            normalized = {
                "4\ufffd7 jam": "4–7 jam",
                "8\ufffd10 jam": "8–10 jam",
                "4-7 jam": "4–7 jam",
                "8-10 jam": "8–10 jam"
            }.get(normalized, normalized)

        canonical = {
            v.casefold(): v
            for v in spec["categories"]
        }.get(normalized.casefold())

        if canonical is not None:
            return canonical, None

        if kind == "open_category":
            return None, "unmapped_other_category_review"

        return None, "invalid_category"

    # --------------------------------------------------------
    # DEFAULT
    # --------------------------------------------------------

    return s, None


# ============================================================
# DATE VALIDATION HELPER
# ============================================================

def _matches_date(s, fmt):

    try:
        datetime.strptime(s, fmt)
        return True

    except ValueError:
        return False