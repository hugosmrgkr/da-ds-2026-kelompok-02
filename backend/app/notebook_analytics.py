"""CP4 statistics from notebook data. No file, HTTP, or warehouse writes."""

import json

import numpy as np
import pandas as pd

from .analytics_v2 import age_band
from .notebook_read import QUALITY_FLAGS


TARGETS = ("morning_sbp_avg", "morning_dbp_avg", "evening_sbp_avg", "evening_dbp_avg")
DAILY_BP = ("daily_sbp", "daily_dbp")
OUTCOMES = (*TARGETS, *DAILY_BP)
DELTAS = ("delta_sbp", "delta_dbp")
MINUTES = ("sleep_minutes", "light_minutes", "moderate_minutes", "heavy_minutes", "activity_total_minutes")
FEATURES = (*MINUTES, "caffeine_total_ml", "smoke_count_eda")
DIET = ("salty_food", "fruit", "vegetable")
BINARY = ("Tidak", "Ya")
UNITS = {
    **dict.fromkeys((*OUTCOMES, *DELTAS), "mmHg"), **dict.fromkeys(MINUTES, "menit"),
    "caffeine_total_ml": "mL", "smoke_count_eda": "kali/hari",
}
SMOKE_GROUPS = ("Tidak perokok", "Merokok hari ini", "Tidak merokok hari ini")
MED_GROUPS = ("Tanpa laporan penggunaan obat", "Riwayat penggunaan, Ya hari ini", "Riwayat penggunaan, Tidak hari ini")
MED_DAILY_GROUPS = ("Tidak pernah melaporkan minum obat", "Minum obat hari ini (Ya)", "Pernah Ya, hari ini Tidak")
DAY_TYPES = ("Hari kerja", "Akhir pekan")
CONTEXTS = ("Merokok", "Minum kopi, teh, atau minuman berkafein", "Berolahraga")
REVIEW_PERIODS = {"batch_praktik_20261212_003035_870452": "2026-12-03"}
# The supplied final EDA notebook explicitly reviews observations from 3 Dec.
# This exact batch was reproduced from the supplied raw/profile files with all
# 75 original preprocessing cells; its values equal the supplied final CSV.
# Bind the policy to all three content hashes, so rerunning the same notebook
# with a new timestamp run_id preserves the analysis, while unrelated datasets
# do not inherit the historical source-period assumption.
REVIEW_DATASETS = {
    (
        "54d6fe44cf56e963336e001fa08fd732373cbfb0d2adfa1ac4998c50deb81c40",
        "0d9974e9718b93733432dd763423a3266f6c8e94d60a27cf9d9a42503749cfef",
        "c5f7556c1f6423ca2eef2407078afcdb19d09c8317496bf0ae80c9740af2a72a",
    ): "2026-12-03",
}
FILTER_KEYS = ("gender", "province", "city", "occupation", "education", "age_group",
               "respondent_id", "start_date", "end_date", "session")


def _records(rows):
    return json.loads(pd.DataFrame(rows).to_json(orient="records", date_format="iso", double_precision=15))


def _source_review_start(metadata):
    identity = tuple(metadata.get(field) for field in ("data_version", "profile_sha256", "quality_sha256"))
    return REVIEW_DATASETS.get(identity, REVIEW_PERIODS.get(metadata.get("run_id")))


def _categories(answer, history, levels):
    valid = answer.isin(BINARY)
    result = pd.Series(None, index=answer.index, dtype="object")
    result.loc[valid & ~history & answer.eq("Tidak")] = levels[0]
    result.loc[valid & history & answer.eq("Ya")] = levels[1]
    result.loc[valid & history & answer.eq("Tidak")] = levels[2]
    return result


def _prepare(snapshot):
    columns = ["respondent_id", "age", "gender", "province", "city", "occupation", "education", "bp_medication_profile"]
    day = snapshot.daily.merge(snapshot.profiles[columns], on="respondent_id", validate="many_to_one")
    numeric = [*MINUTES, "caffeine_total_ml", "smoke_count", "age"]
    day[numeric] = day[numeric].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    day["age"] = day["age"].where(day["age"].between(0, 120))
    for field in TARGETS:
        reading = field.removesuffix("_avg")
        first, second = (pd.to_numeric(day[reading + suffix], errors="coerce") for suffix in ("1", "2"))
        day[field] = ((first + second) / 2).replace([np.inf, -np.inf], np.nan)
    for measure in ("sbp", "dbp"):
        morning, evening = (day[f"{session}_{measure}_avg"] for session in ("morning", "evening"))
        day["daily_" + measure] = (morning + evening) / 2
        day["delta_" + measure] = evening - morning

    conflict = day["flag_smoking_conflict"].eq(True)
    day["smoked_eda"] = day["smoked"].mask(conflict)
    day["smoke_count_eda"] = day["smoke_count"].mask(conflict)
    # New descriptive cohort uses only non-conflicting daily answers, computed
    # across the complete batch before filters. It is not a lifetime diagnosis.
    valid_smoke = day["smoked_eda"].isin(BINARY)
    valid_n = valid_smoke.groupby(day["respondent_id"]).transform("sum")
    smoke_n = day["smoked_eda"].eq("Ya").groupby(day["respondent_id"]).transform("sum")
    fraction = smoke_n.div(valid_n.where(valid_n.gt(0)))
    day["smoking_habit"] = pd.cut(fraction, [-0.001, 0, 0.5, 1],
                                  labels=["0% hari", ">0–50% hari", ">50% hari"], include_lowest=True)
    day["pernah_ya_merokok"] = day["smoked"].eq("Ya").groupby(day["respondent_id"]).transform("any")
    day["kategori_merokok"] = _categories(day["smoked_eda"], day["pernah_ya_merokok"], SMOKE_GROUPS)
    day["pernah_ya_obat"] = day["medication"].eq("Ya").groupby(day["respondent_id"]).transform("any")
    profile_available = set(day["respondent_id"]) == set(snapshot.profiles["respondent_id"]) and day["bp_medication_profile"].isin(BINARY).all()
    day["riwayat_penggunaan_obat"] = (
        day["pernah_ya_obat"] | day["bp_medication_profile"].eq("Ya") if profile_available else day["pernah_ya_obat"]
    )
    med_levels = MED_GROUPS if profile_available else MED_DAILY_GROUPS
    day["kategori_obat"] = _categories(day["medication"], day["riwayat_penggunaan_obat"], med_levels)
    day["jenis_hari"] = np.where(day["date"].dt.day_of_week.ge(5), DAY_TYPES[1], DAY_TYPES[0])
    ids = sorted(day["respondent_id"].unique())
    day["kode_responden_eda"] = day["respondent_id"].map({rid: f"R{i:02d}" for i, rid in enumerate(ids, 1)})
    return day, med_levels, bool(profile_available)


def _filter(day, query):
    mask = pd.Series(True, index=day.index)
    for field in ("gender", "province", "city", "occupation", "education", "respondent_id"):
        if query.get(field):
            mask &= day[field].eq(query[field])
    if query.get("age_group"):
        mask &= day["age"].map(age_band).eq(query["age_group"])
    if query.get("start_date"):
        mask &= day["date"].ge(pd.Timestamp(query["start_date"]))
    if query.get("end_date"):
        mask &= day["date"].le(pd.Timestamp(query["end_date"]))
    return day.loc[mask]


def _distribution(day, fields):
    rows = []
    for field in fields:
        values = day[field].dropna()
        quartiles = values.quantile([.25, .5, .75])
        rows.append({
            "variabel": field, "satuan": UNITS[field], "grain": "respondent_date",
            "available": bool(len(values)), "n_catatan": len(values),
            "n_responden": day.loc[values.index, "respondent_id"].nunique(),
            "missing": len(day) - len(values), "mean": values.mean(), "std": values.std(),
            "min": values.min(), "q1": quartiles.loc[.25], "median": quartiles.loc[.5],
            "q3": quartiles.loc[.75], "max": values.max(),
        })
    return _records(rows)


def _daily_trend(day):
    measures = [*OUTCOMES, "sleep_minutes", "activity_total_minutes", "caffeine_total_ml"]
    grouped = day.groupby("date", sort=True)
    trend = grouped[measures].mean()
    if trend.empty:
        return []
    trend["n_catatan"] = grouped.size()
    trend["n_responden"] = grouped["respondent_id"].nunique()
    trend["n_catatan_per_variabel"] = grouped[measures].count().to_dict(orient="records")
    calendar = pd.date_range(trend.index.min(), trend.index.max(), freq="D")
    for field in DAILY_BP:
        trend[field + "_rolling7"] = trend[field].reindex(calendar).rolling(7, min_periods=7).mean()
    return _records(trend.assign(date=trend.index.strftime("%Y-%m-%d")))


def _session_comparison(day):
    rows = []
    for measure in ("sbp", "dbp"):
        morning, evening, delta = f"morning_{measure}_avg", f"evening_{measure}_avg", f"delta_{measure}"
        pairs = day[["respondent_id", morning, evening, delta]].dropna()
        by_person = pairs.groupby("respondent_id")[delta].mean()
        rows.append({
            "ukuran": measure.upper(), "satuan": "mmHg", "available": bool(len(pairs)),
            "n_pasangan_hari": len(pairs), "n_responden": len(by_person),
            "mean_pagi": pairs[morning].mean(), "mean_malam": pairs[evening].mean(),
            "mean_selisih_harian": pairs[delta].mean(), "median_selisih_harian": pairs[delta].median(),
            "persen_malam_lebih_tinggi": 100 * pairs[delta].gt(0).mean(),
            "mean_selisih_bobot_setara_responden": by_person.mean(),
            "median_selisih_per_responden": by_person.median(),
            "n_responden_mean_selisih_positif": int(by_person.gt(0).sum()),
        })
    return _records(rows)


def _group_stats(day, field, groups, levels=None, outcomes=OUTCOMES):
    valid = groups.notna()
    buckets = {key: frame for key, frame in day.loc[valid].groupby(groups[valid], observed=True)}
    rows = []
    for level in levels if levels is not None else buckets:
        data = buckets.get(level, day.iloc[0:0])
        people = data.groupby("respondent_id")[list(outcomes)].mean()
        rows.append({
            "variabel": field, "kategori": str(level), "satuan": UNITS.get(field),
            "available": bool(len(data)), "grain": "respondent_date",
            "n_catatan": len(data), "n_responden": len(people), "n_catatan_valid": int(valid.sum()),
            "persen_dari_catatan_valid": 100 * len(data) / valid.sum() if valid.any() else None,
            "n_catatan_per_outcome": data[list(outcomes)].count().to_dict(),
            "n_responden_per_outcome": people[list(outcomes)].count().to_dict(),
            "mean_catatan": data[list(outcomes)].mean().to_dict(), "mean_per_responden": people.mean().to_dict(),
        })
    return _records(rows)


def _within_categories(day, field, low="Tidak", high="Ya", outcomes=OUTCOMES):
    rows = []
    for outcome in outcomes:
        eligible = day.loc[day[field].isin([low, high]), ["respondent_id", field, outcome]].dropna()
        pooled = eligible.groupby(field)[outcome].mean()
        paired = eligible.groupby(["respondent_id", field], observed=True)[outcome].mean().unstack()
        paired = paired.reindex(columns=[low, high]).dropna()
        delta = paired[high] - paired[low]
        rows.append({
            "variabel": field, "outcome": outcome, "satuan": "mmHg", "compare": high, "reference": low,
            "available": bool(len(delta)), "n_catatan_valid": len(eligible),
            "n_responden_valid": eligible["respondent_id"].nunique(), "n_responden_kedua_kategori": len(delta),
            "selisih_pooled": pooled.get(high, np.nan) - pooled.get(low, np.nan),
            "mean_selisih_dalam_responden": delta.mean(), "median_selisih_dalam_responden": delta.median(),
        })
    return _records(rows)


def _corr(first, second, *, rank=False):
    pair = pd.concat([first, second], axis=1).dropna()
    if len(pair) < 3 or pair.nunique().min() < 2:
        return None
    if rank:
        pair = pair.rank(method="average")
    return pair.iloc[:, 0].corr(pair.iloc[:, 1])


def _correlations(day):
    rows = []
    for feature in FEATURES:
        for outcome in OUTCOMES:
            pairs = day[["respondent_id", feature, outcome]].dropna()
            by_person = pairs.groupby("respondent_id")[[feature, outcome]]
            person_means = by_person.mean()
            centered = pairs[[feature, outcome]] - by_person.transform("mean")
            pearson = _corr(pairs[feature], pairs[outcome])
            rows.append({
                "variabel": feature, "outcome": outcome, "satuan_variabel": UNITS[feature], "satuan_outcome": "mmHg",
                "available": pearson is not None, "n_catatan_pasangan": len(pairs), "n_responden": len(person_means),
                "n_responden_variasi_keduanya": int(by_person.nunique().gt(1).all(axis=1).sum()),
                "pearson_pooled": pearson, "spearman_pooled": _corr(pairs[feature], pairs[outcome], rank=True),
                "pearson_antar_responden": _corr(person_means[feature], person_means[outcome]),
                "pearson_dalam_responden": _corr(centered[feature], centered[outcome]),
            })
    return _records(rows)


def _age(day):
    table = day.loc[day["age"].between(0, 120)]
    grouped = table.groupby("respondent_id")
    people = grouped[list(OUTCOMES)].mean().assign(age=grouped["age"].first(), n_catatan=grouped.size())
    rows = []
    for low, data in people.groupby(people["age"].floordiv(10).mul(10)):
        rows.append({
            "kelompok_umur": f"{int(low)}-{min(int(low) + 9, 120)} tahun",
            "n_responden": len(data), "n_catatan": int(data["n_catatan"].sum()),
            "umur_min": int(data["age"].min()), "umur_max": int(data["age"].max()),
            "n_catatan_per_outcome": table.loc[table["respondent_id"].isin(data.index), list(OUTCOMES)].count().to_dict(),
            "n_responden_per_outcome": data[list(OUTCOMES)].count().to_dict(),
            **{f"mean_{field}": data[field].mean() for field in OUTCOMES},
        })
    correlations = [{
        "outcome": field, "n_responden": int(people[["age", field]].dropna().shape[0]),
        "pearson": _corr(people["age"], people[field]), "spearman": _corr(people["age"], people[field], rank=True),
    } for field in OUTCOMES]
    return {"available": bool(len(people)), "grain": "respondent", "satuan_umur": "tahun", "satuan_bp": "mmHg",
            "groups": _records(rows), "correlations": _records(correlations)}


def _lifestyle(day, med_levels, session):
    smoke = day.loc[day["kategori_merokok"].eq(SMOKE_GROUPS[1]) & day["smoke_count_eda"].gt(0)]
    def exact(values):
        levels = sorted(values.dropna().unique())
        return pd.Categorical(values, categories=levels, ordered=True)

    context = []
    for name, prefix in (("Pagi", "morning"), ("Malam", "evening")):
        if session and session != name:
            continue
        observed = day[f"{prefix}_context"].astype("string")
        for activity in CONTEXTS:
            matches = observed.str.contains(activity, regex=False, na=False)
            groups = matches.map({True: "Dilaporkan", False: "Tidak dilaporkan"}).where(observed.notna() & observed.ne(""))
            outcomes = (f"{prefix}_sbp_avg", f"{prefix}_dbp_avg")
            context.extend({"sesi": name, "kegiatan_30_menit": activity, **row} for row in _group_stats(
                day, f"{prefix}_context", groups, ("Dilaporkan", "Tidak dilaporkan"), outcomes
            ))

    result = {
        "age": _age(day),
        "smoking_habit": _group_stats(day, "smoking_habit", day["smoking_habit"],
                                      ("0% hari", ">0–50% hari", ">50% hari")),
        "gender": _group_stats(day, "gender", day["gender"].where(day["gender"].notna() & day["gender"].ne(""))),
        "activity_intensity": [row for field in ("light_minutes", "moderate_minutes", "heavy_minutes")
                               for row in _group_stats(day, field, pd.cut(day[field], [-.01, 0, 30, 60, np.inf],
                                        labels=["0", ">0–30", ">30–60", ">60"]), ("0", ">0–30", ">30–60", ">60"))],
        "sleep": _group_stats(day, "sleep_minutes", exact(day["sleep_minutes"])),
        "sleep_bands": _group_stats(day, "sleep_minutes", pd.cut(day["sleep_minutes"],
            [0, 360, 420, 540, np.inf], right=False, labels=["<6 jam", "6–<7 jam", "7–<9 jam", "≥9 jam"]),
            ("<6 jam", "6–<7 jam", "7–<9 jam", "≥9 jam")),
        "activity": _group_stats(day, "activity_total_minutes", pd.cut(
            day["activity_total_minutes"], [-.01, 0, 30, 60, np.inf], labels=["0", ">0–30", ">30–60", ">60"])),
        "caffeine": _group_stats(day, "caffeine_total_ml", pd.cut(
            day["caffeine_total_ml"], [-.01, 0, 200, 400, np.inf], labels=["0", ">0–200", ">200–400", ">400"])),
        "smoking_frequency": _group_stats(smoke, "smoke_count_eda", exact(smoke["smoke_count_eda"])),
        "smoking_frequency_bands": _group_stats(smoke, "smoke_count_eda", pd.cut(
            smoke["smoke_count_eda"], [0, 3, 6, 9, np.inf], labels=["1–3", "4–6", "7–9", "≥10"]),
            ("1–3", "4–6", "7–9", "≥10")),
        "diet": [row for field in DIET for row in _group_stats(day, field, day[field], BINARY)],
        "smoking": _group_stats(day, "kategori_merokok", day["kategori_merokok"], SMOKE_GROUPS, (*OUTCOMES, *DELTAS)),
        "medication": _group_stats(day, "kategori_obat", day["kategori_obat"], med_levels, (*OUTCOMES, *DELTAS)),
        "measurement_context": context,
        "calendar_days": _group_stats(day, "jenis_hari", day["jenis_hari"], DAY_TYPES, (*OUTCOMES, *DELTAS)),
    }
    result["within_respondent"] = [
        row for field, scope in (
            *((field, day) for field in DIET),
            ("smoked_eda", day.loc[day["pernah_ya_merokok"]]),
            ("medication", day.loc[day["riwayat_penggunaan_obat"]]),
        ) for row in _within_categories(scope, field)
    ]
    result["within_respondent"].extend(_within_categories(day, "kategori_merokok", SMOKE_GROUPS[2], SMOKE_GROUPS[1], (*OUTCOMES, *DELTAS)))
    result["within_respondent"].extend(_within_categories(day, "kategori_obat", med_levels[2], med_levels[1], (*OUTCOMES, *DELTAS)))
    result["within_respondent"].extend(_within_categories(day, "jenis_hari", *DAY_TYPES, (*OUTCOMES, *DELTAS)))
    return result


def _summary(day):
    measures = [*OUTCOMES, *DELTAS, *MINUTES, "caffeine_total_ml"]
    return {
        "available": bool(len(day)), "n_catatan": len(day), "n_responden": int(day["respondent_id"].nunique()),
        "n_tanggal": int(day["date"].nunique()), "n_merokok_valid": int(day["smoked_eda"].notna().sum()),
        "n_catatan_per_variabel": day[measures].count().to_dict(),
        **{f"mean_{field}": day[field].mean() for field in measures},
    }


def _sensitivity(day, full, review_start, profile_available, medication_assumption):
    scenarios = {
        "utama_semua": day, "sensitivitas_tanpa_outlier_iqr": day.loc[~day["flag_outlier"]],
        "sensitivitas_tanpa_flag_review": day.loc[~day["flag_needs_review"]],
    }
    if review_start is not None:
        scenarios["sensitivitas_periode_sumber"] = day.loc[day["date"].lt(pd.Timestamp(review_start))]
    result = {
        "source_review_start": review_start,
        "scenarios": [{"skenario": key, "summary": _records([_summary(data)])[0], "correlations": _correlations(data)}
                      for key, data in scenarios.items()],
        "medication_assumption": {"available": False, "label": "ASUMSI - BUKAN DATA AKTUAL", "rows": []},
    }
    if medication_assumption and profile_available:
        candidates = full.loc[full["bp_medication_profile"].eq("Ya") & ~full["pernah_ya_obat"], "respondent_id"].unique()
        if len(candidates) == 1:
            history = day["riwayat_penggunaan_obat"] & ~day["respondent_id"].isin(candidates)
            groups = _categories(day["medication"], history, MED_GROUPS)
            result["medication_assumption"].update(
                available=True, rows=_group_stats(day, "kategori_obat", groups, MED_GROUPS, (*OUTCOMES, *DELTAS))
            )
    return result


def _variability(day):
    grouped = day.groupby("respondent_id")[list(OUTCOMES)]
    means, deviations = grouped.mean(), grouped.std()
    return _records([{
        "variabel": field, "satuan": "mmHg", "grain": "respondent",
        "available": bool(means[field].notna().any()), "n_responden": len(means),
        "n_responden_valid": int(means[field].notna().sum()),
        "mean_dari_mean_responden": means[field].mean(), "sd_antar_mean_responden": means[field].std(),
        "median_sd_dalam_responden": deviations[field].median() if deviations[field].notna().any() else None,
        "n_responden_dengan_sd": int(deviations[field].notna().sum()),
        "min_mean_responden": means[field].min(), "max_mean_responden": means[field].max(),
    } for field in OUTCOMES])


def _respondent_summary(day):
    groups = day.groupby("kode_responden_eda", sort=True)
    summary = groups.agg(n_catatan=("date", "size"), n_hari=("date", "nunique"))
    # This object is only included after the HTTP caller authorizes individual
    # detail. Keep the display code stable across filters; do not expose source
    # IDs, names, full conditions, or profile submission answers.
    for field in ("age", "gender", "province", "city", "occupation", "education"):
        summary[field] = groups[field].first()
    summary["first_date"] = groups["date"].min().dt.strftime("%Y-%m-%d")
    summary["last_date"] = groups["date"].max().dt.strftime("%Y-%m-%d")
    for field in (*OUTCOMES, *DELTAS):
        summary[f"mean_{field}"] = groups[field].mean()
        summary[f"sd_{field}"] = groups[field].std()
    for field in ("sleep_minutes", "activity_total_minutes", "caffeine_total_ml"):
        summary[f"mean_{field}"] = groups[field].mean()
    trend = day[["kode_responden_eda", "date", *OUTCOMES]].sort_values(["kode_responden_eda", "date"])
    return {"rows": _records(summary.reset_index()),
            "trend": _records(trend.assign(date=trend["date"].dt.strftime("%Y-%m-%d")))}


def _quality_summary(day):
    """Keep review flags distinct from missing measurements and unavailable fields.

    The notebook deliberately retains outliers and flagged days in its main EDA.
    A flag is a reason to review or a restriction for a particular analysis, not
    a count of invalid rows to discard from every dashboard denominator.
    """
    flags = {flag: int(day[flag].sum()) for flag in QUALITY_FLAGS}
    complete_sessions = sum(
        int(day[list(targets)].notna().all(axis=1).sum())
        for targets in (TARGETS[:2], TARGETS[2:])
    )
    statuses = {
        "no_detected_issue": int((~day["flag_inconsistency"] & ~day["flag_outlier"]).sum()),
        "inconsistency": int((day["flag_inconsistency"] & ~day["flag_outlier"]).sum()),
        "outlier": int((~day["flag_inconsistency"] & day["flag_outlier"]).sum()),
        "inconsistency_and_outlier": int((day["flag_inconsistency"] & day["flag_outlier"]).sum()),
    }
    return {
        "grain": "respondent_date", "n_catatan": len(day), "flags": flags,
        "retained_rows": len(day), "review_rows": flags["flag_needs_review"],
        "quality_status_counts": statuses,
        "complete_bp_sessions": complete_sessions, "total_bp_sessions": 2 * len(day),
        "daily_target_complete": int(day[list(TARGETS)].notna().all(axis=1).sum()),
        "missing_values": {field: int(day[field].isna().sum()) for field in (*TARGETS, *FEATURES)},
        "unavailable_variables": ["stress", "sitting"],
        "definitions": {
            "review_rows": "Catatan tetap disimpan. Penanda review tidak berarti seluruh nilainya tidak valid; satu catatan dapat memiliki beberapa flag.",
            "complete_bp_sessions": "Sesi dengan dua pembacaan sistolik dan dua pembacaan diastolik tersedia untuk rerata notebook, bukan penilaian klinis.",
            "missing_values": "Nilai tidak tersedia setelah proyeksi analitik; konflik merokok hanya mengosongkan variabel merokok pada view EDA.",
            "unavailable_variables": "Variabel yang tidak dikumpulkan pada formulir final; tidak dihitung sebagai kegagalan preprocessing.",
        },
    }


def analytics_notebook(snapshot, query=None, *, include_respondents=False,
                       medication_assumption=False, source_review_start=None):
    """Return the internal CP4 EDA payload. Individual detail requires caller authorization."""
    result = {"available": snapshot.available, "contract_version": "cp4-eda-v1",
              "reason_code": snapshot.reason_code, "metadata": snapshot.metadata}
    if not snapshot.available:
        return result
    query = query or {}
    full, med_levels, profile_available = _prepare(snapshot)
    day = _filter(full, query)
    session = query.get("session")
    target_fields = TARGETS
    if session in ("Pagi", "Malam"):
        target_fields = TARGETS[:2] if session == "Pagi" else TARGETS[2:]
    review_start = source_review_start if source_review_start is not None else _source_review_start(snapshot.metadata)
    if review_start is not None:
        review_start = pd.Timestamp(review_start).date().isoformat()
    return {
        **result,
        "scope": {"grain": "respondent_date", "filters": [k for k in FILTER_KEYS if query.get(k) is not None],
                  "session": session, "medication_profile_available": profile_available,
                  "units": UNITS, "session_filter_applies_to": ["distributions:session_bp", "measurement_context"]},
        "summary": _records([_summary(day)])[0],
        "daily_trend": _daily_trend(day),
        "session_comparison": _session_comparison(day),
        "respondent_variability": _variability(day),
        "respondent_summary": _respondent_summary(day) if include_respondents else None,
        "distributions": _distribution(day, (*target_fields, *DAILY_BP, *DELTAS, *FEATURES)),
        "lifestyle_associations": _lifestyle(day, med_levels, session),
        "correlations": _correlations(day),
        "sensitivity": _sensitivity(day, full, review_start, profile_available, medication_assumption),
        "quality": _quality_summary(day),
    }
