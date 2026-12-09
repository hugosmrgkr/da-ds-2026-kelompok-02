"""Kontrak Form Harian revisi 30 kolom; tidak mengubah kontrak CP2 lama."""
import argparse
import csv
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

from .survey_schema import DAILY_FIELDS, parse_value

# Header disalin dari kontrak ekspor terbaru, bukan dari nilai responden.
DAILY_HEADERS_V3 = ['Timestamp',
 '1. ID Responden',
 '2. Tanggal pengamatan',
 '3. Pukul berapa Anda mengukur tekanan darah pagi ini?',
 '4. Berapa angka atas (sistolik) pada pembacaan pertama?',
 '6. Berapa angka bawah (diastolik) pada pembacaan pertama?',
 '7. Berapa angka atas (sistolik) pada pembacaan kedua?',
 '8. Berapa angka bawah (diastolik) pada pembacaan kedua?',
 '9. Dalam 30 menit sebelum pengukuran pagi, apakah Anda melakukan salah satu kegiatan berikut?',
 '10. Pukul berapa Anda mengukur tekanan darah malam ini?',
 '11. Berapa angka atas (sistolik) pada pembacaan pertama?',
 '12. Berapa angka bawah (diastolik) pada pembacaan pertama?',
 '13. Berapa angka atas (sistolik) pada pembacaan kedua?',
 '14. Berapa angka bawah (diastolik) pada pembacaan kedua?',
 '15. Dalam 30 menit sebelum pengukuran malam, apakah Anda melakukan salah satu kegiatan berikut?',
 '16. Aktivitas fisik atau olahraga apa yang Anda lakukan hari ini?',
 '17. Berapa total menit yang Anda gunakan untuk aktivitas fisik berintensitas ringan hari ini?\n'
 'Contoh: Jalan santai, menyapu, mengepel, atau kegiatan fisik ringan lainnya yang tidak membuat napas '
 'terengah-engah dan Anda masih bisa berbicara atau bernyanyi dengan lancar. Hitung total waktu dan '
 'jangan menghitung menit yang sama dua kali.\n'
 'Petunjuk format pengisian: Tulis angkanya saja tanpa kata "menit" karena satuan otomatis dihitung '
 'dalam menit (contoh: tulis 30, bukan 30 menit).\n'
 'Jika tidak ada, isi 0.',
 '18. Berapa total menit yang Anda gunakan untuk aktivitas fisik berintensitas sedang hari ini?\n'
 'Contoh: Jalan cepat, bersepeda santai, senam ringan, atau kegiatan yang membuat napas sedikit lebih '
 'cepat dan tubuh mulai berkeringat, tetapi Anda masih bisa berbicara kalimat penuh dengan lancar. '
 'Hitung total waktu dan jangan menghitung menit yang sama dua kali.\n'
 'Petunjuk format pengisian: Tulis angkanya saja tanpa kata "menit" karena satuan otomatis dihitung '
 'dalam menit (contoh: tulis 30, bukan 30 menit).\n'
 'Jika tidak ada, isi 0.',
 '19. Berapa total menit yang Anda gunakan untuk aktivitas fisik berintensitas berat hari ini?\n'
 'Contoh: Lari cepat, bersepeda cepat/menanjak, bermain sepak bola/futsal/bulu tangkis kompetitif, '
 'angkat beban berat, mencangkul, atau aktivitas yang menguras tenaga hingga membuat napas '
 'terengah-engah, detak jantung berpacu cepat, dan Anda sulit berbicara panjang. Hitung total waktu dan '
 'jangan menghitung menit yang sama dua kali.\n'
 'Petunjuk format pengisian: Tulis angkanya saja tanpa kata "menit" karena satuan otomatis dihitung '
 'dalam menit (contoh: tulis 30, bukan 30 menit).\n'
 'Jika tidak ada, isi 0.',
 '20. Berapa jam Anda tidur tadi malam?\n'
 'Petunjuk format pengisian: Tulis angkanya saja tanpa kata "jam" karena satuan otomatis dihitung dalam '
 'jam (contoh: tulis 1, bukan 1 jam). Jika tidak ada, isi 0.',
 'Apakah Anda mengonsumsi makanan asin atau makanan olahan hari ini?',
 'Apakah Anda mengonsumsi buah hari ini?',
 'Apakah Anda mengonsumsi sayur hari ini?',
 '24. Berapa porsi/gelas minuman berkafein RACIKAN atau SEDUHAN (tanpa takaran ml pasti) yang Anda '
 'konsumsi hari ini?\n'
 'Patokan 1 porsi/gelas standar (pilih 0 pada jenis yang tidak dikonsumsi):\n'
 'Kopi: 1 gelas/cup sedang (200 ml) atau 1 sdm bubuk kopi / 1 saset kopi instan (meski diseduh di '
 'tumbler besar).\n'
 'Teh / Cokelat: 1 gelas/cup sedang (200 ml) atau 1 kantong teh celup / 1 sdm bubuk cokelat/matcha.\n'
 'Minuman Energi: 1 saset seduh (misal Extra Joss, Kukubima)\n'
 'Jika tidak mengonsumsi hari ini, pilih 0 untuk ketiga opsi tersedia. [Kopi]',
 '24. Berapa porsi/gelas minuman berkafein RACIKAN atau SEDUHAN (tanpa takaran ml pasti) yang Anda '
 'konsumsi hari ini?\n'
 'Patokan 1 porsi/gelas standar (pilih 0 pada jenis yang tidak dikonsumsi):\n'
 'Kopi: 1 gelas/cup sedang (200 ml) atau 1 sdm bubuk kopi / 1 saset kopi instan (meski diseduh di '
 'tumbler besar).\n'
 'Teh / Cokelat: 1 gelas/cup sedang (200 ml) atau 1 kantong teh celup / 1 sdm bubuk cokelat/matcha.\n'
 'Minuman Energi: 1 saset seduh (misal Extra Joss, Kukubima)\n'
 'Jika tidak mengonsumsi hari ini, pilih 0 untuk ketiga opsi tersedia. [Teh / Cokelat]',
 '24. Berapa porsi/gelas minuman berkafein RACIKAN atau SEDUHAN (tanpa takaran ml pasti) yang Anda '
 'konsumsi hari ini?\n'
 'Patokan 1 porsi/gelas standar (pilih 0 pada jenis yang tidak dikonsumsi):\n'
 'Kopi: 1 gelas/cup sedang (200 ml) atau 1 sdm bubuk kopi / 1 saset kopi instan (meski diseduh di '
 'tumbler besar).\n'
 'Teh / Cokelat: 1 gelas/cup sedang (200 ml) atau 1 kantong teh celup / 1 sdm bubuk cokelat/matcha.\n'
 'Minuman Energi: 1 saset seduh (misal Extra Joss, Kukubima)\n'
 'Jika tidak mengonsumsi hari ini, pilih 0 untuk ketiga opsi tersedia. [Minuman Energi]',
 '25. Jika hari ini Anda mengonsumsi minuman berkafein KEMASAN (berlabel ml) atau yang volumenya Anda '
 'ukur sendiri menggunakan gelas ukur/tumbler berskala ml, tuliskan jenis dan total volumenya:\n'
 'Patokan: Gunakan angka Isi Bersih / Netto (ml) pada kemasan (botol/kaleng/kotak), atau skala angka ml '
 'pada gelas ukur/tumbler untuk minuman siap minum (seperti kopi literan/teko) yang benar-benar Anda '
 'minum.\n'
 'Format penulisan: [Jenis] [Total ml] (pisahkan dengan koma jika lebih dari satu jenis).\n'
 'Contoh 1: Kopi 180 (1 botol kopi 180 ml diminum habis)\n'
 'Contoh 2: Teh 600, Energi 150 (1 botol teh 350 ml + 1 kotak teh 250 ml + 1 botol Kratingdaeng 150 '
 'ml)\n'
 'Contoh 3: Kopi 300 (300 ml kopi siap minum yang ditakar di gelas ukur/tumbler)\n'
 'Kosongkan bagian ini jika seluruh minuman berkafein Anda hari ini sudah dicatat pada pertanyaan 24.',
 '26. Apakah anda merokok hari ini?',
 '27. Berapa kali anda merokok hari ini?\n'
 'Petunjuk format pengisian: Tulis angkanya saja tanpa kata "kali" karena satuan otomatis dihitung '
 'dalam menit (contoh: tulis 1, bukan 1 kali). Jika tidak ada, isi 0.',
 '28. Jika Anda menggunakan obat yang diresepkan untuk tekanan darah, apakah Anda minum obat sesuai '
 'petunjuk hari ini?']

RAW_FIELDS_V3 = (
    "submitted_at", "respondent_id", "date", "morning_time", "morning_sbp1",
    "morning_dbp1", "morning_sbp2", "morning_dbp2", "morning_context",
    "evening_time", "evening_sbp1", "evening_dbp1", "evening_sbp2",
    "evening_dbp2", "evening_context", "activity_type", "light_minutes",
    "moderate_minutes", "heavy_minutes", "sleep_hours", "salty_food", "fruit",
    "vegetable", "coffee_servings", "tea_servings", "energy_servings",
    "packaged_caffeine", "smoked", "smoke_count", "medication",
)
CORE_FIELDS = RAW_FIELDS_V3[:15]
CORE_OUTPUT_FIELDS = ("source_row", "source_kind", *CORE_FIELDS)
DEFAULT_INPUT = "data/private/incoming/catatan_harian.csv"
LEGACY_SPECS = {spec["technical"]: spec for spec in DAILY_FIELDS}

# Provenans batch ini berasal dari sheet Catatan workbook sumber.
ACTUAL_START = date(2026, 10, 28)
ACTUAL_END = date(2026, 12, 2)
SIMULATION_START = date(2026, 12, 3)
SIMULATION_END = date(2026, 12, 8)


def header_key(value):
    return re.sub(r"\s+", " ", value.strip().lstrip("\ufeff").strip()).casefold()


def read_daily_v3(path):
    """Verifikasi header dan lebar setiap record; jangan menebak posisi kolom."""
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        headers = next(reader, [])
        if len(headers) != len(DAILY_HEADERS_V3):
            raise ValueError(f"Form Harian v3 membutuhkan 30 kolom, ditemukan {len(headers)}")
        for i, (actual, expected) in enumerate(zip(headers, DAILY_HEADERS_V3), start=1):
            if header_key(actual) != header_key(expected):
                raise ValueError(f"Header Form Harian v3 tidak cocok pada kolom {i}")
        rows = []
        # Nomor record CSV termasuk header, bukan nomor baris fisik multiline.
        for number, values in enumerate(reader, start=2):
            if len(values) != len(RAW_FIELDS_V3):
                raise ValueError(f"Record {number}: jumlah field bukan 30")
            rows.append((number, dict(zip(RAW_FIELDS_V3, values))))
    if not rows:
        raise ValueError("CSV harian tidak berisi record")
    return rows


def classify_source(day):
    """Hanya berlaku untuk batch 28 Oktober - 8 Desember 2026."""
    if isinstance(day, date):
        if ACTUAL_START <= day <= ACTUAL_END:
            return "actual"
        if SIMULATION_START <= day <= SIMULATION_END:
            return "simulation"
    return "unclassified"


def add_issue(issues, number, field, code):
    issues.append({"source_row": number, "field": field, "code": code})


def parse_field(raw, name, spec, number, issues):
    """Pakai parser repository dengan kontrak formulir aktual (bukan fixture lama).

    Baris simulasi revisi menggunakan format kuesioner baru yang sama; label
    provenans tetap simulation dan tidak pernah diubah menjadi actual.
    """
    value, issue = parse_value(raw[name], spec, synthetic=False)
    if issue:
        add_issue(issues, number, name, issue)
    return value


def preprocess_core(number, raw):
    issues = []
    out = {"source_row": number}
    for name in CORE_FIELDS:
        out[name] = parse_field(raw, name, LEGACY_SPECS[name], number, issues)
    out["source_kind"] = classify_source(out["date"])
    if out["source_kind"] == "unclassified":
        add_issue(issues, number, "date", "source_period_unclassified")
    return out, issues


def preview(rows, transform):
    """Ringkasan agregat saja, tidak menyimpan data atau membuka database."""
    counts, issues = Counter(), Counter()
    for number, raw in rows:
        out, notes = transform(number, raw)
        counts[out["source_kind"]] += 1
        issues.update((n["field"], n["code"]) for n in notes)
    return {"records": len(rows), "source_counts": dict(counts),
            "parse_issues": [{"field": f, "code": c, "count": n}
                             for (f, c), n in sorted(issues.items())]}


def main():
    parser = argparse.ArgumentParser(description="Preview tahap 1 preprocessing Form Harian v3")
    parser.add_argument("--input", default=DEFAULT_INPUT)
    args = parser.parse_args()
    print(json.dumps(preview(read_daily_v3(args.input), preprocess_core), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
