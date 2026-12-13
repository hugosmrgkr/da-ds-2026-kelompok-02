"""Stored evaluation integrity, with a fresh synthetic fixture for current preprocessing.

Historical tuning artifacts remain immutable: a different prepared fingerprint is
rejected instead of being relabeled as compatible with the current pipeline.
"""
from pathlib import Path
import json
import shutil

import numpy as np
import pandas as pd
import pytest
from sklearn.pipeline import Pipeline
from threadpoolctl import threadpool_limits

from app.baseline import TARGET, sha256, text_sha256
from app.model_comparison import NAIVE, column_key, run_comparison
from app.model_tuning import load_tuning

from app.model_evaluation import error_statistics, evaluate_saved_run, validate_prediction_frame

ROOT = Path(__file__).resolve().parents[2]


def test_signed_bias_counts_and_metrics_are_computed_from_pairs():
    stats = error_statistics([100, 110, 120], [102, 107, 120])
    assert stats['bias'] == pytest.approx(-1 / 3)
    assert stats['mae'] == pytest.approx(5 / 3)
    assert stats['rmse'] == pytest.approx(np.sqrt(13 / 3))
    assert stats['median_absolute_error'] == 2 and stats['max_absolute_error'] == 3
    assert (stats['over_count'], stats['under_count'], stats['equal_count']) == (1, 1, 1)


@pytest.mark.parametrize('actual,predicted', [([], []), ([1], [1, 2]), ([np.nan], [1]), ([1], [np.inf])])
def test_invalid_pairs_are_rejected(actual, predicted):
    with pytest.raises(ValueError):
        error_statistics(actual, predicted)


def test_single_origin_has_no_r2_and_no_population_inference():
    stats = error_statistics([123], [120])
    assert stats['r2'] is None and stats['n'] == 1
    assert stats['mae'] == stats['rmse'] == 3


@pytest.fixture
def frames():
    source = pd.DataFrame({'respondent_id': ['SIM001', 'SIM002'], 'asof_date': ['2026-09-18'] * 2,
                           'target': [120., 125.]})
    predictions = source.rename(columns={'target': 'actual'}).assign(model=[119., 123.])
    return source, predictions


def test_alignment_uses_identity_not_csv_order(frames):
    source, predictions = frames
    aligned = validate_prediction_frame(predictions.iloc[::-1], source, 'actual', ['model'])
    assert aligned.respondent_id.tolist() == source.respondent_id.tolist()
    assert aligned.model.tolist() == [119., 123.]


@pytest.mark.parametrize('kind', ['duplicate', 'missing', 'unknown', 'target', 'nonfinite'])
def test_modified_or_invalid_prediction_rows_are_rejected(frames, kind):
    source, predictions = frames
    if kind == 'duplicate':
        predictions = pd.concat([predictions, predictions.iloc[[0]]])
    elif kind == 'missing':
        predictions = predictions.iloc[:1]
    elif kind == 'unknown':
        predictions.loc[0, 'respondent_id'] = 'SIM999'
    elif kind == 'target':
        predictions.loc[0, 'actual'] += 1
    else:
        predictions.loc[0, 'model'] = np.nan
    with pytest.raises(ValueError):
        validate_prediction_frame(predictions, source, 'actual', ['model'])


@pytest.fixture(scope='module')
def current_saved_run(tmp_path_factory):
    """Produce real OOF/test predictions with the current pipeline in temp only.

    Evaluation does not need a new hyperparameter search. Each method has its
    single declared comparison configuration, so its original and selected
    configuration are identical. This fixture adapts those genuine predictions
    to the persisted tuning-evaluation schema; it does not repair old manifests
    or change any production/historical model.
    """
    folder = tmp_path_factory.mktemp('current-stored-evaluation')
    model_dir, report_dir = folder / 'tuning', folder / 'report'
    comparison_dir = folder / 'comparison'
    profile_csv = ROOT / 'data/sample/Data_Responden_Sintetis.csv'
    daily_csv = ROOT / 'data/sample/Data_Harian_Sintetis.csv'
    with threadpool_limits(limits=1):
        comparison = run_comparison(profile_csv, daily_csv, comparison_dir, report_dir)
    predictions = pd.read_csv(report_dir / 'test_predictions.csv')
    historical = predictions[['respondent_id', 'date', 'actual']].rename(columns={'date': 'asof_date'})
    scores = []
    for item in comparison['comparison']:
        name = item['model']
        stages = ['reference'] if name == NAIVE else ['original', 'selected_configuration']
        for stage in stages:
            key = NAIVE if name == NAIVE else name + ' / ' + stage
            historical[key] = predictions[column_key(name)]
            scores.append(dict(model=name, stage=stage, validation=item['validation'],
                               historical_test=item['test']))
    historical.to_csv(report_dir / 'historical_test_predictions.csv', index=False, float_format='%.15g')
    result = dict(schema_version=1, target=TARGET, run_id='evaluation-fixture-' + comparison['run_id'],
                  is_synthetic=True, promoted_to_serving=False, comparison=scores,
                  rows_training=comparison['rows_training'], rows_test=comparison['rows_test'],
                  test_ids=comparison['respondents_test'], provenance=comparison['provenance'])
    model_dir.mkdir()
    # Keep a genuine fitted model and verify its binary hash, even though the
    # evaluator is forbidden to deserialize it or run inference.
    shutil.copyfile(comparison_dir / comparison['model_file'], model_dir / 'selected_model.joblib')
    metrics_file = model_dir / 'tuning_metrics.json'
    metrics_file.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')
    manifest = dict(run_id=result['run_id'], metrics_hash_mode='utf8-lf-v1',
                    metrics_sha256=text_sha256(metrics_file), model_file='selected_model.joblib',
                    model_sha256=sha256(model_dir / 'selected_model.joblib'))
    (model_dir / 'tuning_manifest.json').write_text(json.dumps(manifest) + '\n', encoding='utf-8')
    assert load_tuning(model_dir) == result
    return dict(model_dir=model_dir, report_dir=report_dir, profile_csv=profile_csv,
                daily_csv=daily_csv, source_test=predictions, result=result)


def evaluate_current(fixture, report_dir=None):
    return evaluate_saved_run(fixture['model_dir'], report_dir or fixture['report_dir'],
                              fixture['profile_csv'], fixture['daily_csv'])


def test_current_stored_artifact_evaluation_does_not_fit_predict_or_deserialize(current_saved_run, monkeypatch):
    import joblib
    forbidden = lambda *args, **kwargs: pytest.fail('Evaluation must only read stored predictions, not fit/predict/load a model')
    monkeypatch.setattr(Pipeline, 'fit', forbidden)
    monkeypatch.setattr(Pipeline, 'predict', forbidden)
    monkeypatch.setattr(joblib, 'load', forbidden)
    result, summary, errors, per_id = evaluate_current(current_saved_run)
    assert len(errors) == len(result['comparison']) * result['rows_test']
    assert set(errors.respondent_id) == set(result['test_ids'])
    np.testing.assert_allclose(errors.signed_error, errors.prediction - errors.actual)
    np.testing.assert_allclose(errors.residual, -errors.signed_error)
    np.testing.assert_allclose(errors.absolute_error_minus_naive,
                               errors.absolute_error - errors.naive_absolute_error)
    assert set(per_id.n) == {1} and per_id.r2.isna().all()
    assert set(errors.forecast_start) == set(current_saved_run['source_test'].target_start)
    assert set(errors.forecast_end) == set(current_saved_run['source_test'].target_end)
    assert (summary.under_count + summary.over_count + summary.equal_count == summary.n).all()
    # Independently verify every stored test metric from the actual numeric pairs.
    for _, metric in summary.loc[summary.split.eq('historical_test')].iterrows():
        rows = errors.loc[errors.model.eq(metric.model) & errors.stage.eq(metric.stage)]
        signed = rows.prediction.to_numpy() - rows.actual.to_numpy()
        assert metric.mae == pytest.approx(np.abs(signed).mean())
        assert metric.rmse == pytest.approx(np.sqrt((signed ** 2).mean()))
        assert metric.bias == pytest.approx(signed.mean())
        denominator = ((rows.actual - rows.actual.mean()) ** 2).sum()
        assert metric.r2 == pytest.approx(1 - (signed ** 2).sum() / denominator)
        assert metric.n == len(rows)


def test_historical_preprocessing_fingerprint_remains_rejected(current_saved_run):
    historical_dir = ROOT / 'models/tuning_week10'
    historical = load_tuning(historical_dir)
    current = current_saved_run['result']
    # The archived run still points to the original unchanged source CSV bytes,
    # but its prepared representation predates the current normalization rules.
    for field in ('profile_sha256', 'daily_sha256'):
        assert historical['provenance'][field] == current['provenance'][field]
    assert historical['provenance']['prepared_content_sha256'] != current['provenance']['prepared_content_sha256']
    before = {path.name: sha256(path) for path in historical_dir.iterdir() if path.is_file()}
    with pytest.raises(ValueError, match='Fingerprint data yang diproses berbeda'):
        evaluate_saved_run(historical_dir, ROOT / 'reports/week10_tuning',
                           current_saved_run['profile_csv'], current_saved_run['daily_csv'])
    assert {path.name: sha256(path) for path in historical_dir.iterdir() if path.is_file()} == before


def test_tampered_prediction_values_fail_verified_metric_comparison(tmp_path, current_saved_run):
    for name in ['historical_test_predictions.csv', 'validation_predictions.csv']:
        shutil.copyfile(current_saved_run['report_dir'] / name, tmp_path / name)
    path = tmp_path / 'historical_test_predictions.csv'
    frame = pd.read_csv(path)
    frame.loc[0, NAIVE] += 5
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match='Metrik CSV'):
        evaluate_current(current_saved_run, tmp_path)


def test_evaluated_card_refresh_is_idempotent_and_refuses_stale_inputs(tmp_path, monkeypatch):
    import json
    from etl import evaluate_week10_models as cli
    from app.baseline import text_sha256
    monkeypatch.setattr(cli, 'ROOT', tmp_path)
    model = tmp_path / 'models/tuning_week10'
    report = tmp_path / 'reports/week10_evaluation'
    model.mkdir(parents=True)
    report.mkdir(parents=True)
    (model / 'tuning_metrics.json').write_text(json.dumps({'run_id': 'test-card'}))
    source = tmp_path / 'predictions.csv'
    source.write_text('fixture')
    analysis = {'run_id': 'test-card', 'selected_model': 'Linear Regression',
                'selected_vs_naive': {'better': 3, 'worse': 4, 'equal': 0},
                'input_hashes': {'predictions.csv': text_sha256(source)},
                'summary': [{'model': 'Linear Regression', 'stage': 'selected_configuration',
                             'split': 'historical_test', 'mae': 2., 'rmse': 3., 'r2': .5,
                             'bias': -1., 'under_count': 4, 'over_count': 3, 'equal_count': 0,
                             'max_absolute_error': 5.}]}
    (report / 'evaluation.json').write_text(json.dumps(analysis))
    card = model / 'MODEL_CARD.md'
    card.write_text('Base card\n')
    cli.refresh_card()
    first = card.read_text()
    cli.refresh_card()
    assert card.read_text() == first and first.count(cli.CARD_MARKER) == 1
    source.write_text('changed')
    card.write_text('Base card\n')
    cli.refresh_card()
    assert card.read_text() == 'Base card\n'
