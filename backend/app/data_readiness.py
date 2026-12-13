
"""Readiness summaries for the Kelola Data page.

Legacy readiness digunakan untuk demo sintetis.
CP4 readiness menggunakan layanan eligibility H+7.

Tidak mengembalikan identitas responden,
jawaban mentah, atau detail kesehatan individu.
"""

from collections import Counter
import pandas as pd


# ============================================================
# LEGACY READINESS — DEMO SINTETIS
# ============================================================

def count_consecutive_windows(
    daily,
    sessions,
    history_days=7,
    target_days=7
):
    """Menghitung window histori dan target untuk model legacy."""

    if daily.empty or sessions.empty:
        return {
            "history_7d_respondents": 0,
            "training_windows_7d": 0,
            "training_window_respondents": 0
        }

    valid = sessions.dropna(
        subset=["sbp_mean", "dbp_mean"]
    ).copy()

    if valid.empty:
        return {
            "history_7d_respondents": 0,
            "training_windows_7d": 0,
            "training_window_respondents": 0
        }

    valid["date"] = pd.to_datetime(
        valid["date"]
    ).dt.normalize()

    daily_dates = daily[
        ["respondent_id", "date"]
    ].drop_duplicates().copy()

    daily_dates["date"] = pd.to_datetime(
        daily_dates["date"]
    ).dt.normalize()

    usable = valid.groupby(
        ["respondent_id", "date"],
        as_index=False
    ).agg(
        sbp_mean=("sbp_mean", "mean")
    )

    usable_dates = set(
        zip(usable.respondent_id, usable.date)
    )

    history_respondents = set()
    training_respondents = set()
    windows = 0

    for rid, group in daily_dates.groupby("respondent_id"):
        dates = sorted(group.date.unique())
        date_set = set(dates)

        for end in dates:

            history = [
                end - pd.Timedelta(days=offset)
                for offset in range(
                    history_days - 1, -1, -1
                )
            ]

            if all(
                (rid, day) in usable_dates
                for day in history
            ):
                history_respondents.add(rid)

            target = [
                end + pd.Timedelta(days=offset)
                for offset in range(
                    1, target_days + 1
                )
            ]

            full = history + target

            if all(
                day in date_set
                and (rid, day) in usable_dates
                for day in full
            ):
                windows += 1
                training_respondents.add(rid)

    return {
        "history_7d_respondents": len(
            history_respondents
        ),
        "training_windows_7d": windows,
        "training_window_respondents": len(
            training_respondents
        )
    }


def build_readiness(
    profiles,
    sessions,
    daily,
    quality,
    source_kind
):
    """Mempertahankan kontrak readiness legacy."""

    profiles_n = len(profiles)
    daily_n = len(daily)
    session_n = len(sessions)

    valid_sessions = (
        int(
            sessions.dropna(
                subset=["sbp_mean", "dbp_mean"]
            ).shape[0]
        )
        if session_n else 0
    )

    dates = (
        pd.to_datetime(
            daily["date"],
            errors="coerce"
        ).dropna()
        if daily_n
        else pd.Series(dtype="datetime64[ns]")
    )

    issue_counts = (
        quality.get("issue_counts", {})
        if isinstance(quality, dict)
        else {}
    )

    row_outcomes = (
        quality.get("row_outcomes", {})
        if isinstance(quality, dict)
        else {}
    )

    profile_rows = row_outcomes.get("profiles", {})
    daily_rows = row_outcomes.get("daily", {})

    windows = count_consecutive_windows(
        daily,
        sessions
    )

    actual = source_kind == "actual"

    return {
        "source_kind": source_kind,

        "label": (
            "DATA AKTUAL"
            if actual
            else "DATA SINTETIS / SIMULASI"
            if source_kind == "synthetic"
            else "BELUM ADA DATA"
        ),

        "profiles": profiles_n,
        "daily_records": daily_n,
        "session_records": session_n,
        "valid_sessions": valid_sessions,

        "date_count": int(
            dates.dt.date.nunique()
        ),

        "min_date": (
            str(dates.min().date())
            if len(dates) else None
        ),

        "max_date": (
            str(dates.max().date())
            if len(dates) else None
        ),

        "profile_quarantined": int(
            profile_rows.get("quarantined", 0)
        ),

        "daily_quarantined": int(
            daily_rows.get("quarantined", 0)
        ),

        "issue_count": int(
            sum(issue_counts.values())
        ),

        "unresolved_session_reviews": (
            int(
                sessions.get(
                    "review_status",
                    pd.Series(dtype=str)
                ).eq("pending_review").sum()
            )
            if "review_status" in sessions
            else 0
        ),

        "sleep_missing": (
            int(daily["sleep_hours"].isna().sum())
            if "sleep_hours" in daily
            else 0
        ),

        "sitting_missing": (
            int(daily["sitting"].isna().sum())
            if "sitting" in daily
            else 0
        ),

        "training_target": "future_7d_mean_sbp",

        "history_7d_respondents": windows[
            "history_7d_respondents"
        ],

        "training_windows_7d": windows[
            "training_windows_7d"
        ],

        "training_window_respondents": windows[
            "training_window_respondents"
        ],

        "ml_status": (
            "pending_actual_validation"
            if actual
            else "synthetic_technical_check_only"
            if source_kind == "synthetic"
            else "no_data"
        ),

        "ml_note": (
            "Jumlah window teknis; belum membuktikan "
            "kelayakan ilmiah atau persetujuan target."
            if source_kind in ("actual", "synthetic")
            else "Belum ada data untuk dihitung."
        )
    }


# ============================================================
# CP4 READINESS — MODEL AKTUAL H+7
# ============================================================

def build_h7_readiness(snapshot, release):
    """Menghitung ringkasan kelayakan prediksi H+7.

    Menggunakan eligibility_h7 milik Anggota 2.
    Tidak melakukan training atau inferensi model.

    Caller wajib melakukan otorisasi sebelum
    membaca snapshot data aktual.
    """

    from .feature_engineering import HISTORY, HORIZON

    from .prediction_h7 import (
        CONTRACT_VERSION,
        eligibility_h7
    )

    result = {
        "contract_version": CONTRACT_VERSION,
        "source_kind": snapshot.source_kind,
        "available": False,
        "source_run_id": None,
        "data_version": None,
        "model_run_id": None,
        "history_days": HISTORY,
        "horizon_days": HORIZON,
        "origin_date": None,
        "cutoff": None,
        "target_date": None,
        "forecast_eligible_respondents": None,
        "forecast_total_respondents": None,
        "reason_codes": []
    }

    # --------------------------------------------------------
    # Validasi ketersediaan snapshot aktual.
    # --------------------------------------------------------

    if (
        not snapshot.available
        or snapshot.source_kind != "actual"
    ):
        reason = (
            snapshot.reason_code
            or "SOURCE_NOT_ACTUAL"
        )

        allowed_reasons = {
            "SOURCE_NOT_ACTUAL",
            "PROVENANCE_UNAVAILABLE",
            "INVALID_SNAPSHOT",
            "BATCH_MISMATCH"
        }

        result["reason_codes"] = [
            reason
            if reason in allowed_reasons
            else "INVALID_SNAPSHOT"
        ]

        return result

    result["source_run_id"] = snapshot.metadata.get(
        "run_id"
    )

    result["data_version"] = snapshot.metadata.get(
        "data_version"
    )

    # --------------------------------------------------------
    # Validasi daftar responden dari snapshot internal.
    # --------------------------------------------------------

    ids = snapshot.profiles.get("respondent_id")

    if (
        ids is None
        or ids.empty
        or not ids.is_unique
        or not all(
            isinstance(rid, str) and rid.strip()
            for rid in ids
        )
    ):
        result["reason_codes"] = [
            "INVALID_SNAPSHOT"
        ]

        return result

    result["forecast_total_respondents"] = len(ids)

    # Kondisi yang hanya memengaruhi kelayakan individu.
    respondent_reasons = {
        "UNKNOWN_TO_MODEL",
        "HISTORY_GAP",
        "TIMESTAMP_CONFLICT",
        "LATE_SUBMISSION",
        "INVALID_HISTORY_BP"
    }

    # Kondisi yang menghambat pemeriksaan kelayakan
    # pada tingkat snapshot atau release model.
    global_reasons = {
        "SOURCE_NOT_ACTUAL",
        "PROVENANCE_UNAVAILABLE",
        "INVALID_SNAPSHOT",
        "MODEL_UNAVAILABLE",
        "BATCH_MISMATCH",
        "INVALID_INPUT",
        "ORIGIN_BEFORE_MODEL_CUTOFF",
        "ORIGIN_NOT_VERIFIED"
    }

    eligible_count = 0
    reasons = set()

    # --------------------------------------------------------
    # Menggunakan layanan eligibility Anggota 2.
    # --------------------------------------------------------

    for respondent_id in ids:

        status = eligibility_h7(
            snapshot,
            respondent_id,
            None,
            release
        )

        for field in (
            "origin_date",
            "cutoff",
            "target_date",
            "model_run_id"
        ):
            result[field] = status.get(field)

        if status["eligible"]:
            eligible_count += 1
            continue

        codes = set(
            status.get("reason_codes", [])
        )

        # Responden tidak memenuhi persyaratan model.
        # Pemeriksaan dapat dilanjutkan ke responden lain.
        if codes and codes <= respondent_reasons:
            reasons.update(codes)
            continue

        # Jika snapshot atau release bermasalah,
        # kelayakan seluruh batch belum dapat ditentukan.
        result["reason_codes"] = (
            sorted(codes & global_reasons)
            or ["INVALID_SNAPSHOT"]
        )

        return result

    # --------------------------------------------------------
    # Hanya mengembalikan hasil agregat.
    # --------------------------------------------------------

    result["available"] = True

    result["forecast_eligible_respondents"] = (
        eligible_count
    )

    result["reason_codes"] = sorted(reasons)

    return result
