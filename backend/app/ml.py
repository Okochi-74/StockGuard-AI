"""Small, transparent anomaly detection helper using Isolation Forest."""
from sklearn.ensemble import IsolationForest
import numpy as np



def find_anomalies(rows: list[dict]) -> list[dict]:
    """Score amount, item-count and discount features. Small samples use safe fallback."""
    if len(rows) < 5:
        return [{**row, "is_anomaly": False, "anomaly_score": 0.0, "note": "At least five rows are required for this demo analysis."} for row in rows]

    features = np.array([
        [float(row.get("amount", 0)), float(row.get("item_count", 0)), float(row.get("discount_percent", 0))]
        for row in rows
    ], dtype=float)
    model = IsolationForest(contamination="auto", random_state=42, n_estimators=150)
    model.fit(features)
    predictions = model.predict(features)
    raw_scores = model.decision_function(features)
    return [
        {
            **row,
            "is_anomaly": bool(predictions[index] == -1),
            "anomaly_score": round(float(-raw_scores[index]), 4),
            "note": "Unusual pattern; review transaction context before drawing conclusions." if predictions[index] == -1 else "No anomaly flagged by this demo model.",
        }
        for index, row in enumerate(rows)
    ]
