"""Recompute the published example with the original CatBoost runtime."""
import json
from pathlib import Path

import numpy as np
from catboost import CatBoostRegressor

models = Path(__file__).resolve().parents[1] / "service" / "models"
plan = json.loads((models / "plan.json").read_bytes())
matrix = np.asarray(plan["matrix"])
assert matrix.shape == (10033, 52)
predictions = []
for seed in plan["seeds"]:
    model = CatBoostRegressor().load_model(str(models / f"model_{seed}.json"), format="json")
    assert model.feature_names_ == plan["features"]
    predictions.append(model.predict(matrix, prediction_type="Exponent", thread_count=2))

np.testing.assert_allclose(
    np.mean(predictions, axis=0),
    [row["score"] for row in plan["rows"]],
    atol=1e-10,
    rtol=0,
)
print(f"Verified {len(predictions)} models and {len(matrix)} example scores.")
