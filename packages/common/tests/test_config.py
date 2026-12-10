from pathlib import Path

import pytest
from common.config import Settings


def test_settings_inference_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OFFLINE_MODE", raising=False)
    settings = Settings()
    assert settings.llm_base_url == "http://llm-server:8080/v1"
    assert settings.ml_inference_base_url == "http://ml-inference:8081"
    assert settings.ml_inference_device in ("cpu", "cuda")
    assert settings.embedding_dim == 1024
    assert settings.llm_gpu_layers >= 0
    assert settings.llm_parallel_slots >= 1
    assert settings.llm_bg_max_concurrency >= 1
    assert settings.ml_batch_max_size >= 1
    assert settings.ml_batch_max_wait_ms >= 1
    assert settings.offline_mode is False


def test_settings_offline_mode_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OFFLINE_MODE", "true")
    settings = Settings()
    assert settings.offline_mode is True


def test_settings_planner_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for var in (
        "ORCHESTRATOR_POLL_INTERVAL_SECONDS",
        "PLANNER_TEMPERATURE",
        "PLANNER_MIN_SUB_QUESTIONS",
        "PLANNER_MAX_SUB_QUESTIONS",
        "PLANNER_MIN_QUERIES_PER_SUBQUESTION",
        "PLANNER_MAX_QUERIES_PER_SUBQUESTION",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = Settings()
    assert settings.orchestrator_poll_interval_seconds == 2.0
    assert settings.planner_temperature == 0.2
    assert settings.planner_min_sub_questions == 3
    assert settings.planner_max_sub_questions == 7
    assert settings.planner_min_queries_per_subquestion == 2
    assert settings.planner_max_queries_per_subquestion == 5


def test_settings_planner_env_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORCHESTRATOR_POLL_INTERVAL_SECONDS", "5.5")
    monkeypatch.setenv("PLANNER_TEMPERATURE", "0.35")
    monkeypatch.setenv("PLANNER_MIN_SUB_QUESTIONS", "4")
    monkeypatch.setenv("PLANNER_MAX_SUB_QUESTIONS", "6")
    monkeypatch.setenv("PLANNER_MIN_QUERIES_PER_SUBQUESTION", "3")
    monkeypatch.setenv("PLANNER_MAX_QUERIES_PER_SUBQUESTION", "4")

    settings = Settings()
    assert settings.orchestrator_poll_interval_seconds == 5.5
    assert settings.planner_temperature == 0.35
    assert settings.planner_min_sub_questions == 4
    assert settings.planner_max_sub_questions == 6
    assert settings.planner_min_queries_per_subquestion == 3
    assert settings.planner_max_queries_per_subquestion == 4
