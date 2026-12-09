import pytest
import torch
from ml_inference.engine import MLEngine, ModelNotLoadedError, last_token_pooling


def test_last_token_pooling_right_padding() -> None:
    # batch_size=2, seq_len=4, hidden_dim=3
    hidden_states = torch.tensor(
        [
            [[1.0, 1.0, 1.0], [2.0, 2.0, 2.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
            [[5.0, 5.0, 5.0], [6.0, 6.0, 6.0], [7.0, 7.0, 7.0], [0.0, 0.0, 0.0]],
        ]
    )
    # mask: first item has 2 tokens (seq_len=2), second has 3 tokens (seq_len=3)
    attention_mask = torch.tensor([[1, 1, 0, 0], [1, 1, 1, 0]])

    pooled = last_token_pooling(hidden_states, attention_mask)
    # last token for first item should be [2.0, 2.0, 2.0]
    assert torch.allclose(pooled[0], torch.tensor([2.0, 2.0, 2.0]))
    # last token for second item should be [7.0, 7.0, 7.0]
    assert torch.allclose(pooled[1], torch.tensor([7.0, 7.0, 7.0]))


def test_last_token_pooling_left_padding() -> None:
    # batch_size=3, seq_len=4, hidden_dim=3 with variable sequence lengths (1, 2, 4)
    hidden_states = torch.tensor(
        [
            [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [1.0, 2.0, 3.0]],
            [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]],
            [[1.0, 1.0, 1.0], [2.0, 2.0, 2.0], [3.0, 3.0, 3.0], [10.0, 11.0, 12.0]],
        ]
    )
    attention_mask = torch.tensor(
        [
            [0, 0, 0, 1],
            [0, 0, 1, 1],
            [1, 1, 1, 1],
        ]
    )

    pooled = last_token_pooling(hidden_states, attention_mask)
    assert torch.allclose(pooled[0], torch.tensor([1.0, 2.0, 3.0]))
    assert torch.allclose(pooled[1], torch.tensor([7.0, 8.0, 9.0]))
    assert torch.allclose(pooled[2], torch.tensor([10.0, 11.0, 12.0]))


def test_compute_embeddings_fails_fast_when_models_not_loaded() -> None:
    engine = MLEngine(device="cpu", embedding_dim=1024)
    with pytest.raises(ModelNotLoadedError):
        engine.compute_embeddings(["High entropy alloy phase transition"])


def test_compute_rerank_fails_fast_when_models_not_loaded() -> None:
    engine = MLEngine(device="cpu")
    with pytest.raises(ModelNotLoadedError):
        engine.compute_rerank(query="metallurgical alloys", documents=["Doc A on metallurgy"])


def test_compute_embeddings_fallback_and_mrl() -> None:
    engine = MLEngine(device="cpu", embedding_dim=1024, allow_fallback=True)
    texts = ["High entropy alloy phase transition", "Austenite grain growth"]
    embeddings = engine.compute_embeddings(texts)
    assert len(embeddings) == 2
    assert len(embeddings[0]) == 1024
    # Check L2-normalization (norm close to 1.0)
    norm = sum(x * x for x in embeddings[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-4


def test_compute_rerank_fallback() -> None:
    engine = MLEngine(device="cpu", allow_fallback=True)
    docs = ["Doc A on metallurgy", "Doc B on polymers", "Doc C on ceramics"]
    results = engine.compute_rerank(
        query="metallurgical alloys",
        documents=docs,
        return_documents=True,
        top_n=2,
    )
    assert len(results) == 2
    assert results[0].relevance_score >= results[1].relevance_score
    assert results[0].document is not None


def test_compute_rerank_chunks_forward_passes_by_batch_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from common.config import settings

    batch_sizes: list[int] = []

    class FakeTokenizer:
        pad_token_id = 0
        eos_token_id = 0

        def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
            if "<|im_start|>" in text or "<|im_end|>" in text:
                return [1]
            return [2] * len(text)

    class FakeModel:
        def __call__(
            self,
            input_ids: torch.Tensor,
            attention_mask: torch.Tensor,
            logits_to_keep: int = 1,
        ) -> SimpleNamespace:
            assert logits_to_keep == 1
            batch_sizes.append(int(input_ids.shape[0]))
            logits = torch.zeros((input_ids.shape[0], 1, 4), dtype=torch.float32)
            # Score proportionally to body token count without saturating softmax.
            for idx in range(input_ids.shape[0]):
                body_len = int((input_ids[idx] == 2).sum().item())
                logits[idx, 0, 1] = float(body_len) * 0.5
                logits[idx, 0, 2] = 0.0
            return SimpleNamespace(logits=logits)

    monkeypatch.setattr(settings, "ml_batch_max_size", 2)
    engine = MLEngine(device="cpu")
    engine.models_loaded = True
    engine.reranker_tokenizer = FakeTokenizer()
    engine.reranker_model = FakeModel()
    engine.yes_id = 1
    engine.no_id = 2

    results = engine.compute_rerank(
        query="q",
        documents=["a", "bbbb", "cc", "dddddd", "eee"],
        return_documents=True,
        top_n=3,
    )
    assert batch_sizes == [2, 2, 1]
    assert len(results) == 3
    assert [r.index for r in results] == [3, 1, 4]
