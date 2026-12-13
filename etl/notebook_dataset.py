"""Read the finalized notebook batch without running the survey cleaners."""

import csv
from dataclasses import dataclass
from datetime import date, datetime, time
from hashlib import sha256
from io import StringIO
import json
import math
from pathlib import Path
import re


DEFAULT_FOLDER = Path(__file__).resolve().parents[1] / "data/private/notebook_work"
DAILY_FILE = "hasil_preprocessing_final.csv"
PROFILE_FILE = "form_awal.csv"
QUALITY_FILE = "laporan_kualitas_per_baris.csv"
STATUS_FILE = "status_data_preparation.json"
SESSIONS = {"Pagi": "morning", "Malam": "evening"}
READINGS = ("sbp1", "dbp1", "sbp2", "dbp2")
BINARY_FIELDS = ("salty_food", "fruit", "vegetable", "smoked", "medication")
MINUTE_FIELDS = ("light_minutes", "moderate_minutes", "heavy_minutes", "activity_total_minutes", "sleep_minutes")
DAILY_COLUMNS = (
    "source_row", "source_kind", "submitted_at", "respondent_id", "date",
    *(f"{prefix}_{field}" for prefix in SESSIONS.values() for field in ("time", *READINGS, "context")),
    "activity_type", *MINUTE_FIELDS, *BINARY_FIELDS[:4], "smoke_count", "medication", "caffeine_total_ml",
)
QUALITY_FLAGS = (
    "flag_smoking_conflict", "flag_timestamp_conflict", "flag_inconsistency", "flag_outlier", "flag_needs_review",
)
QUALITY_COLUMNS = ("source_row", *QUALITY_FLAGS, "quality_status")
PROFILE_FIELDS = {
    1: "respondent_id", 3: "age", 4: "gender", 5: "province", 6: "city",
    7: "occupation", 9: "education", 10: "diagnosed_bp", 11: "bp_medication",
    12: "diabetes", 13: "kidney", 14: "cholesterol", 15: "heart", 16: "stroke",
    17: "mother_bp", 18: "father_bp", 20: "family_diabetes", 21: "family_heart",
    22: "height_cm", 23: "weight_kg", 24: "usual_activity", 25: "active_days_week",
}
CONDITION_FIELDS = tuple(PROFILE_FIELDS[n] for n in PROFILE_FIELDS if 10 <= n <= 21)


class NotebookDataError(ValueError):
    """Input or warehouse cannot safely be used for this batch."""


@dataclass
class NotebookBatch:
    run_id: str
    hashes: dict
    source_verified_independently: bool
    profiles: dict
    days: dict
    quality: dict

    @property
    def summary(self):
        return {
            "run_id": self.run_id,
            "hashes": self.hashes,
            "source_verified_independently": self.source_verified_independently,
            "profiles": len(self.profiles),
            "daily": len(self.days),
            "dates": len({day for _, day in self.days}),
            "review_rows": sum(row["flag_needs_review"] for row in self.quality.values()),
        }

    @property
    def quality_summary(self):
        """Aggregate import evidence, separate from the immutable batch manifest."""
        dates = [day for _, day in self.days]
        complete_sessions = sum(
            all(row[f"{prefix}_{reading}"] is not None for reading in READINGS)
            for row in self.days.values() for prefix in SESSIONS.values()
        )
        return {
            "grain": "respondent_date", "retained_rows": len(self.days),
            "review_rows": sum(row["flag_needs_review"] for row in self.quality.values()),
            "flags": {flag: sum(row[flag] for row in self.quality.values()) for flag in QUALITY_FLAGS},
            "total_bp_sessions": len(self.days) * len(SESSIONS),
            "complete_bp_sessions": complete_sessions,
            "min_date": min(dates).isoformat() if dates else None,
            "max_date": max(dates).isoformat() if dates else None,
            "source_verified_independently": self.source_verified_independently,
            "message": (
                "Flag kualitas berasal dari notebook dan dipertahankan. Review bukan jumlah seluruh baris tidak valid. "
                "Kelayakan prediksi H+7 diperiksa terpisah berdasarkan histori, waktu pengiriman, dan model yang sesuai."
            ),
        }


def _read(folder, name):
    try:
        return (folder / name).read_bytes()
    except OSError:
        raise NotebookDataError(f"Tidak dapat membaca {name}.") from None


def _csv(raw, name, columns=None):
    try:
        reader = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        headers = reader.fieldnames
        if not headers or len(set(headers)) != len(headers) or (columns and set(headers) != set(columns)):
            raise NotebookDataError(f"Header {name} tidak cocok dengan kontrak.")
        rows = list(reader)
    except (UnicodeError, csv.Error):
        raise NotebookDataError(f"Format CSV {name} tidak valid.") from None
    if not rows or any(None in row or None in row.values() for row in rows):
        raise NotebookDataError(f"CSV {name} kosong atau memiliki jumlah nilai yang salah.")
    return headers, rows


def _integer(value):
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError
    result = int(value)
    if result > 2_147_483_647:
        raise ValueError
    return result


def _number(value):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def _local_datetime(value):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d{1,6})?", value):
        raise ValueError
    return datetime.fromisoformat(value)


def _observation_date(value):
    parsed = date.fromisoformat(value)
    if value != parsed.isoformat():
        raise ValueError
    return parsed


def _clock(value):
    if not re.fullmatch(r"\d\d:\d\d(?::\d\d)?", value):
        raise ValueError
    time.fromisoformat(value)
    return value


def _id(value):
    if not value or len(value) > 40 or value != value.strip() or value.upper().startswith("SIM"):
        raise ValueError
    return value


def _binary(value):
    if value not in ("Ya", "Tidak"):
        raise ValueError
    return value


def _boolean(value):
    if value not in ("True", "False"):
        raise ValueError
    return value == "True"


def _profile_number(value, unit, parser):
    # Convert the documented form representation into its typed warehouse value.
    match = re.fullmatch(rf"\s*([0-9]+(?:\.[0-9]+)?)\s*(?:{unit})?\s*", value, re.IGNORECASE)
    if not match:
        raise ValueError
    return parser(match[1])


def _profiles(raw):
    headers, rows = _csv(raw, PROFILE_FILE)
    columns = {}
    for number, name in PROFILE_FIELDS.items():
        matches = [h for h in headers if h.startswith(f"{number}. ")]
        if len(matches) != 1:
            raise NotebookDataError("Header profil tidak cocok dengan formulir awal.")
        columns[name] = matches[0]
    if "Timestamp" not in headers or columns["respondent_id"] != "1. ID Responden":
        raise NotebookDataError("Header ID atau timestamp profil tidak valid.")
    profiles = {}
    numeric = {
        "age": ("tahun", _integer), "height_cm": ("cm", _number),
        "weight_kg": ("kg", _number), "active_days_week": ("hari", _integer),
    }
    limits = {"gender": 35, "province": 100, "city": 100, "occupation": 220, "education": 150}
    for index, row in enumerate(rows, start=2):
        try:
            values = {field: row[column].strip() or None for field, column in columns.items()}
            respondent = _id(row[columns["respondent_id"]])
            if respondent in profiles:
                raise ValueError
            for field, (unit, parser) in numeric.items():
                if values[field] is not None:
                    values[field] = _profile_number(values[field], unit, parser)
            if any(len(values[field] or "") > size for field, size in limits.items()):
                raise ValueError
            values["submitted_at"] = datetime.strptime(row["Timestamp"], "%d/%m/%Y %H:%M:%S")
            values["conditions_json"] = json.dumps(
                {field: values.pop(field) for field in CONDITION_FIELDS}, ensure_ascii=False
            )
            height, weight = values["height_cm"], values["weight_kg"]
            values["bmi"] = round(weight / (height / 100) ** 2, 3) if height and weight else None
            profiles[respondent] = values
        except (ValueError, OverflowError):
            raise NotebookDataError(f"Skema, tipe, atau kunci profil tidak valid (baris {index}).") from None
    return profiles


def _days(raw, profiles):
    _, rows = _csv(raw, DAILY_FILE, DAILY_COLUMNS)
    converters = {
        "source_row": _integer, "submitted_at": _local_datetime, "date": _observation_date,
        "respondent_id": _id, "smoke_count": _integer, "caffeine_total_ml": _number,
        **dict.fromkeys(MINUTE_FIELDS, _integer), **dict.fromkeys(BINARY_FIELDS, _binary),
        **{f"{prefix}_time": _clock for prefix in SESSIONS.values()},
        **{f"{prefix}_{field}": _number for prefix in SESSIONS.values() for field in READINGS},
    }
    required = {"source_row", "submitted_at", "date", "respondent_id"}
    days, seen_rows = {}, set()
    for index, row in enumerate(rows, start=2):
        try:
            for field, convert in converters.items():
                row[field] = convert(row[field]) if row[field] or field in required else None
            for field in ("activity_type", "morning_context", "evening_context"):
                row[field] = row[field] or None
            key = row["respondent_id"], row["date"]
            if row["source_kind"] != "actual" or key[0] not in profiles or key in days:
                raise ValueError
            if row["source_row"] < 1 or row["source_row"] in seen_rows:
                raise ValueError
            if any(len(row[f"{prefix}_context"] or "") > 220 for prefix in SESSIONS.values()):
                raise ValueError
            days[key] = row
            seen_rows.add(row["source_row"])
        except ValueError:
            raise NotebookDataError(f"Tipe, sumber, atau kunci catatan harian tidak valid (baris {index}).") from None
    return days, seen_rows


def _quality(raw, expected_rows):
    _, rows = _csv(raw, QUALITY_FILE, QUALITY_COLUMNS)
    quality = {}
    for index, row in enumerate(rows, start=2):
        try:
            key = _integer(row.pop("source_row"))
            flags = {name: _boolean(row[name]) for name in QUALITY_FLAGS}
            inconsistency, outlier = flags["flag_inconsistency"], flags["flag_outlier"]
            label = {
                (False, False): "no_detected_issue", (True, False): "inconsistency",
                (False, True): "outlier", (True, True): "inconsistency_and_outlier",
            }[inconsistency, outlier]
            if key in quality or row["quality_status"] != label or flags["flag_needs_review"] != (inconsistency or outlier):
                raise ValueError
            if (flags["flag_smoking_conflict"] or flags["flag_timestamp_conflict"]) and not inconsistency:
                raise ValueError
            quality[key] = {**flags, "quality_status": label}
        except ValueError:
            raise NotebookDataError(f"Flag atau kunci kualitas tidak valid (baris {index}).") from None
    if set(quality) != expected_rows:
        raise NotebookDataError("Pemetaan source_row dataset dan laporan kualitas tidak cocok.")
    return quality


def read_batch(folder=DEFAULT_FOLDER):
    folder = Path(folder)
    try:
        status = json.loads(_read(folder, STATUS_FILE).decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError):
        raise NotebookDataError("Status batch bukan JSON valid.") from None
    if not isinstance(status, dict) or status.get("status") != "READY" or status.get("profile_verified") is not True:
        raise NotebookDataError("Status batch harus READY dengan profil terverifikasi.")
    run = status.get("run_id")
    if not isinstance(run, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run):
        raise NotebookDataError("Identitas batch tidak valid.")
    if status.get("file_final") != DAILY_FILE or status.get("quality_file") != QUALITY_FILE:
        raise NotebookDataError("Nama file dalam status batch tidak cocok.")
    if type(status.get("source_verified_independently")) is not bool:
        raise NotebookDataError("Status verifikasi sumber harus boolean.")
    inputs = {name: _read(folder, name) for name in (DAILY_FILE, PROFILE_FILE, QUALITY_FILE)}
    hashes = {name: sha256(content).hexdigest() for name, content in inputs.items()}
    for name, field in ((DAILY_FILE, "sha256"), (PROFILE_FILE, "profile_sha256"), (QUALITY_FILE, "quality_sha256")):
        if status.get(field) != hashes[name]:
            raise NotebookDataError(f"SHA-256 {name} tidak cocok dengan status batch.")
    profiles = _profiles(inputs[PROFILE_FILE])
    days, keys = _days(inputs[DAILY_FILE], profiles)
    quality = _quality(inputs[QUALITY_FILE], keys)
    counts = {"rows": len(days), "columns": len(DAILY_COLUMNS), "review_rows": sum(q["flag_needs_review"] for q in quality.values())}
    if any(type(status.get(key)) is not int or status[key] != value for key, value in counts.items()):
        raise NotebookDataError("Jumlah baris, kolom, atau baris review berbeda dari status batch.")
    return NotebookBatch(run, hashes, status["source_verified_independently"], profiles, days, quality)
