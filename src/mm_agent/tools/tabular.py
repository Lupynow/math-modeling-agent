"""Numerical adapters. Keep held-out rows separate until scoring."""

import warnings
from collections import Counter

import numpy as np

from ..contracts import Criteria, Matrix, Series, ToolResult


def forecast(data: Series) -> ToolResult:
    import pandas as pd
    from statsmodels.tools.sm_exceptions import ConvergenceWarning

    # The original standalone template modifies warning filters at import time.
    with warnings.catch_warnings():
        from .._ml.time_series_forecast_template import TimeSeriesForecaster

    index = pd.to_datetime([m + "-01" for m in data.months]) + pd.offsets.MonthEnd()
    series = pd.Series(data.values, index=pd.DatetimeIndex(index, freq=pd.offsets.MonthEnd()))
    train, valid = series.iloc[:-12], series.iloc[-12:]

    fits = []

    def predict(name, history, steps):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ConvergenceWarning)
            return fit_predict(name, history, steps)

    def fit_predict(name, history, steps):
        model = TimeSeriesForecaster(history)
        optimizer = "lbfgs"
        if name == "ARIMA":
            fit = model.fit_arima(order=(1, 1, 0), verbose=False)
        else:
            fit = model.fit_sarima(order=(1, 0, 0), seasonal_order=(0, 1, 0, 12), verbose=False)
        if not fit.mle_retvals.get("converged", False):
            # Retry the same statistical model with a derivative-free optimizer.
            optimizer = "powell"
            if name == "SARIMA":
                fit = model.model.fit(method="powell", maxiter=100, disp=False)
            else:
                fit = model.model.fit(method_kwargs={"method": "powell", "maxiter": 100})
            model.model_fit = fit
        if not fit.mle_retvals.get("converged", False):
            raise ValueError(f"{name} 拟合未收敛")
        fits.append({"model": name, "months": len(history), "optimizer": optimizer})
        frame = model.forecast(steps=steps)
        if not np.isfinite(frame.to_numpy()).all():
            raise ValueError("预测值或置信区间非有限数")
        return frame

    scores = {}
    for name in ("ARIMA", "SARIMA"):
        predictions = predict(name, train, 12)
        if not predictions.index.equals(valid.index):
            raise ValueError("验证期月份未完整覆盖")
        scores[name] = {
            "mae": float((predictions.forecast - valid).abs().mean()),
            "predictions": predictions.forecast.tolist(),
        }
    best = min(scores, key=lambda x: scores[x]["mae"])
    future = predict(best, series, 1)
    return ToolResult(
        tool="forecast",
        status="ok",
        values={
            "months": data.months[-12:],
            "actual": valid.tolist(),
            "scores": scores,
            "model": best,
            "fits": fits,
            "month": future.index[0].strftime("%Y-%m"),
            "unit": data.unit,
            "forecast": float(future.forecast.iloc[0]),
            "lower": float(future.lower_ci.iloc[0]),
            "upper": float(future.upper_ci.iloc[0]),
        },
    )


def split(data: Matrix):
    from sklearn.model_selection import train_test_split

    counts = Counter(data.labels)
    if len(counts) < 2 or len(counts) > 100 or min(counts.values()) < 5:
        raise ValueError("需要 2 至 100 个类别，每类至少 5 个样本")
    return train_test_split(
        np.arange(len(data.rows)), test_size=0.2, stratify=data.labels, random_state=42
    )


def classify(data: Matrix) -> ToolResult:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import confusion_matrix, f1_score

    train, test = split(data)
    x = np.array(data.rows)
    y = np.array(data.labels)
    clf = RandomForestClassifier(n_estimators=100, random_state=42, n_jobs=1)
    clf.fit(x[train], y[train])
    pred = clf.predict(x[test])
    labels = sorted(set(data.labels))
    return ToolResult(
        tool="classify",
        status="ok",
        values={
            "classes": labels,
            "test_rows": test.tolist(),
            "actual": y[test].tolist(),
            "predictions": pred.tolist(),
            "macro_f1": float(f1_score(y[test], pred, average="macro", zero_division=0)),
            "confusion": confusion_matrix(y[test], pred, labels=labels).tolist(),
        },
    )


def rank(data: Criteria) -> ToolResult:
    from .._evaluation.topsis_template import topsis

    x = np.asarray(data.rows)
    for i, direction in enumerate(data.directions):
        col = x[:, i] if direction == "pos" else np.max(x[:, i]) - x[:, i]
        if np.linalg.norm(col) <= 1e-12:
            raise ValueError(f"指标 {data.columns[i]} 正向化后为零列，无法归一化")
    scores, _ = topsis(x, np.asarray(data.weights), data.directions)
    if not np.isfinite(scores).all():
        raise ValueError("评价得分非有限数")
    ranks = (
        1 + len(scores) - np.searchsorted(np.sort(scores), scores + 1e-9, side="right")
    ).tolist()
    return ToolResult(
        tool="rank",
        status="ok",
        values={
            "names": data.labels,
            "scores": scores.tolist(),
            "ranks": ranks,
            "winners": [name for name, r in zip(data.labels, ranks, strict=True) if r == 1],
        },
    )
