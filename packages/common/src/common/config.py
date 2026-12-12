from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Storage & Database
    database_url: str = "postgresql+asyncpg://rd_user:rd_secret@postgres:5432/metallurgy_rag"
    s3_endpoint_url: str = "http://seaweedfs:8333"
    s3_access_key: str = "any"
    s3_secret_key: str = "any"
    s3_bucket_name: str = "papers"

    # Local LLM Server (llama.cpp)
    llm_base_url: str = "http://llm-server:8080/v1"
    llm_api_key: str = "EMPTY"
    llm_model_name: str = "Qwen3.8-27B"
    llm_model_file: str = "Qwen3.8-27B-UD-Q4_K_M.gguf"
    llama_cpp_image_tag: str = "server-cuda"
    llm_ctx_size: int = 32768
    llm_gpu_layers: int = 28
    llm_parallel_slots: int = 4
    llm_bg_max_concurrency: int = 3
    llm_request_timeout_seconds: float = 300.0
    llm_enable_thinking: bool = True
    novelty_search_limit: int = 15
    novelty_rerank_max_candidates: int = 20

    # ML Inference Service (Qwen3-Embedding & Qwen3-Reranker)
    models_dir: str = "./models"
    ml_inference_base_url: str = "http://ml-inference:8081"
    ml_inference_device: Literal["cpu", "cuda"] = "cpu"
    embedding_model_name: str = "Qwen/Qwen3-Embedding-0.6B"
    embedding_dim: int = 1024
    reranker_model_name: str = "Qwen/Qwen3-Reranker-0.6B"
    ml_batch_max_size: int = 32
    ml_batch_max_wait_ms: int = 10
    ml_inference_timeout_seconds: float = 60.0
    torch_num_threads: int = 4

    # External & Ingestion
    pdf_parser_url: str = "http://pdf-parser:5001"
    parser_http_timeout: float = 60.0
    parser_task_timeout: float = 600.0
    parser_poll_interval: float = 2.0
    parser_min_chars_per_page: int = 50
    parser_table_mode: str = "accurate"
    chunk_max_chars: int = 1500
    chunk_overlap_chars: int = 200
    chunk_max_table_chars: int = 2400
    offline_mode: bool = False
    http_proxy: str | None = None
    egress_timeout: float = 30.0

    openalex_api_key: str = ""
    semantic_scholar_api_key: str = ""
    unpaywall_email: str = "rd@example.com"
    core_api_key: str = ""
    lens_api_key: str = ""

    # Orchestrator & Search Planner
    orchestrator_poll_interval_seconds: float = 2.0
    planner_temperature: float = 0.2
    planner_min_sub_questions: int = 3
    planner_max_sub_questions: int = 7
    planner_min_queries_per_subquestion: int = 2
    planner_max_queries_per_subquestion: int = 5


settings = Settings()
