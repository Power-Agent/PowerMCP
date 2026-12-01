"""Strict JSON serialization regressions for PyPSA MCP responses."""

import json
import math
import sys

import numpy as np
import pandas as pd
import pytest

from powermcp.registry import TOOLS

_PYPSA_DIR = str(TOOLS["pypsa"].resolve_server_dir())
if _PYPSA_DIR not in sys.path:
    sys.path.insert(0, _PYPSA_DIR)

import pypsa_mcp  # noqa: E402

_to_serializable = pypsa_mcp._to_serializable


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (float("inf"), "Infinity"),
        (float("-inf"), "-Infinity"),
        (float("nan"), "NaN"),
        (np.float64("inf"), "Infinity"),
        (np.float32("-inf"), "-Infinity"),
        (np.float64("nan"), "NaN"),
    ],
)
def test_non_finite_scalars_are_preserved_as_json_strings(value, expected):
    converted = _to_serializable(value)

    assert converted == expected
    assert json.dumps(converted, allow_nan=False) == json.dumps(expected)


def test_numpy_arrays_are_recursively_converted():
    converted = _to_serializable(np.array([1.25, np.inf, -np.inf, np.nan]))

    assert converted == [1.25, "Infinity", "-Infinity", "NaN"]
    json.dumps(converted, allow_nan=False)


def test_nested_component_details_are_strict_json_compatible():
    payload = {
        "generator": {
            "p_nom": np.float64(12.5),
            "p_nom_max": np.float64(np.inf),
            "p_nom_min": np.float64(-np.inf),
            "p_set": np.float64(np.nan),
            "status": True,
        },
        "series": (np.int64(2), np.array([np.nan, 3.0])),
    }

    converted = _to_serializable(payload)

    assert converted == {
        "generator": {
            "p_nom": 12.5,
            "p_nom_max": "Infinity",
            "p_nom_min": "-Infinity",
            "p_set": "NaN",
            "status": True,
        },
        "series": [2, ["NaN", 3.0]],
    }
    json.dumps(converted, allow_nan=False)


def test_finite_values_and_nulls_keep_their_types():
    converted = _to_serializable(
        {"zero": 0.0, "negative": -2.5, "count": np.int64(4), "missing": None}
    )

    assert converted == {"zero": 0.0, "negative": -2.5, "count": 4, "missing": None}
    assert isinstance(converted["zero"], float)
    assert isinstance(converted["count"], int)
    assert math.isfinite(converted["negative"])
    json.dumps(converted, allow_nan=False)


def test_pandas_series_and_index_are_recursively_converted():
    series = pd.Series([1.5, np.inf, -np.inf, np.nan])
    index = pd.Index([1.0, np.nan, np.inf])

    converted_series = _to_serializable(series)
    converted_index = _to_serializable(index)

    assert converted_series == [1.5, "Infinity", "-Infinity", "NaN"]
    assert converted_index == [1.0, "NaN", "Infinity"]
    json.dumps(converted_series, allow_nan=False)
    json.dumps(converted_index, allow_nan=False)
