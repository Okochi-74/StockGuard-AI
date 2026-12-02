from backend.app.ml import find_anomalies


def test_anomaly_detector_returns_one_result_per_record():
    rows = [
        {"transaction": f"T-{index}", "amount": 100 + index * 10, "item_count": 1 + index % 3, "discount_percent": index}
        for index in range(8)
    ]
    results = find_anomalies(rows)
    assert len(results) == len(rows)
    assert all("is_anomaly" in row and "anomaly_score" in row for row in results)


def test_anomaly_detector_handles_small_samples():
    results = find_anomalies([{"transaction": "T-1", "amount": 100, "item_count": 1, "discount_percent": 0}])
    assert results[0]["is_anomaly"] is False
    assert "At least five" in results[0]["note"]
