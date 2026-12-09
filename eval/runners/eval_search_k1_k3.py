from typing import TypedDict


class RankingScore(TypedDict):
    recall_at_1: float
    recall_at_3: float
    relevant_positions: dict[str, int | None]


class QuestionResult(TypedDict):
    id: str
    query: str
    before: RankingScore
    after: RankingScore


def compute_recall(golden_dois: set[str], retrieved_dois: set[str]) -> float:
    if not golden_dois:
        return 0.0
    return len(golden_dois & retrieved_dois) / len(golden_dois)


async def evaluate() -> None:
    import json
    from pathlib import Path
    from uuid import uuid4

    from api.services.corpus_search import find_corpus_candidates, rerank_candidates
    from common.db.models import ChunkModel, PaperModel, TopicModel, TopicPaperModel
    from common.db.session import async_session_factory, close_db
    from common.inference import InferenceClient

    dataset = json.loads(
        Path(__file__).with_name("metallurgy_search_cases.json").read_text(encoding="utf-8")
    )
    topic_id = uuid4()
    paper_id = uuid4()
    fragments = dataset["fragments"]
    label_by_id = {uuid4(): label for label in fragments}
    questions = dataset["questions"]
    title = "Контрольные фрагменты"
    section = "Без раздела"
    results: list[QuestionResult] = []
    try:
        async with InferenceClient() as client, async_session_factory() as session:
            embeddings = await client.embed_documents(
                [
                    f"Title: {title}\nSection: {section}\n\n{content}"
                    for content in fragments.values()
                ]
            )
            session.add_all(
                [
                    TopicModel(id=topic_id, query="Контрольный набор по металлургии"),
                    PaperModel(
                        id=paper_id,
                        title=title,
                        source="eval",
                        access_status="full_text",
                    ),
                ]
            )
            await session.flush()
            session.add(TopicPaperModel(topic_id=topic_id, paper_id=paper_id))
            session.add_all(
                [
                    ChunkModel(
                        id=chunk_id,
                        paper_id=paper_id,
                        content=fragments[label],
                        section=section,
                        embedding=embedding,
                    )
                    for (chunk_id, label), embedding in zip(
                        label_by_id.items(), embeddings, strict=True
                    )
                ]
            )
            await session.flush()
            for question in questions:
                query = question["query"]
                candidates = await find_corpus_candidates(
                    session, client, topic_id=topic_id, query=query
                )
                ranked = await rerank_candidates(client, query, candidates, top_k=len(fragments))
                relevant = set(question["relevant"])
                before = [label_by_id[chunk.chunk_id] for chunk in candidates]
                after = [label_by_id[chunk.chunk_id] for chunk in ranked]
                results.append(
                    {
                        "id": question["id"],
                        "query": query,
                        "before": score_ranking(relevant, before),
                        "after": score_ranking(relevant, after),
                    }
                )
            # The uncommitted corpus is discarded when the session closes.
    finally:
        await close_db()
    mean = {
        phase: {
            "recall_at_1": sum(result[phase]["recall_at_1"] for result in results) / len(results),
            "recall_at_3": sum(result[phase]["recall_at_3"] for result in results) / len(results),
        }
        for phase in ("before", "after")
    }
    print(json.dumps({"mean": mean, "questions": results}, ensure_ascii=False, indent=2))


def score_ranking(relevant: set[str], ranked: list[str]) -> RankingScore:
    positions = {label: index for index, label in enumerate(ranked, start=1)}
    return {
        "recall_at_1": compute_recall(relevant, set(ranked[:1])),
        "recall_at_3": compute_recall(relevant, set(ranked[:3])),
        "relevant_positions": {label: positions.get(label) for label in sorted(relevant)},
    }


if __name__ == "__main__":
    import asyncio

    asyncio.run(evaluate())
