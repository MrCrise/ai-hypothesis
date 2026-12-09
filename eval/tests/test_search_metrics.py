from runners.eval_search_k1_k3 import score_ranking


def test_search_metrics_capture_rank_changes_and_missing_evidence() -> None:
    relevant = {"target", "missing"}
    before = score_ranking(relevant, ["a", "b", "c", "target"])
    after = score_ranking(relevant, ["target", "a", "b", "c"])

    assert before == {
        "recall_at_1": 0.0,
        "recall_at_3": 0.0,
        "relevant_positions": {"missing": None, "target": 4},
    }
    assert after == {
        "recall_at_1": 0.5,
        "recall_at_3": 0.5,
        "relevant_positions": {"missing": None, "target": 1},
    }
