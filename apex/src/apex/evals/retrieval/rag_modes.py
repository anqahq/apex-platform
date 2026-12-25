"""Compare ``rag_mode`` generate vs retrieve on the labeled questions (needs a real model)."""

import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from apex.evals.retrieval.corpus import CORPUS
from apex.evals.retrieval.harness import ingest
from apex.evals.retrieval.questions import QUESTIONS
from apex.ml.rag.embeddings import EmbeddingServiceLike
from apex.ml.rag.answer_chain import AnswerChain
from apex.ml.rag.retriever import KnowledgeBaseRetriever
from apex.runtime import ChatMessage, ModelClient, ModelSpec
from apex.services.rag_tool_service import (
    RAG_MODES,
    KnowledgeBaseSearchParams,
    RAGToolService,
)
from apex.storage.vector_store import ApexVectorStore

AGENT_PROMPT = (
    "You are an assistant. A knowledge base tool returned this output for the question.\n\n"
    "Tool output:\n{tool_output}\n\nQuestion: {question}\n\nAnswer concisely."
)
JUDGE_PROMPT = (
    "Reference passage:\n{gold}\n\nQuestion: {question}\nAnswer: {answer}\n\n"
    "Is the answer correct according to the reference passage? Reply with exactly YES or NO."
)


@dataclass(frozen=True)
class ModeReport:
    mode: str
    questions: int
    accuracy: float
    mean_latency_s: float
    total_tokens: int


def is_yes(text: str) -> bool:
    return text.strip().upper().startswith("YES")


def gold_text(source: str, index: int) -> str:
    return CORPUS[source][index]


def summarize_mode(mode: str, verdicts: list[bool], latencies: list[float], tokens: int) -> ModeReport:
    n = len(verdicts)
    return ModeReport(
        mode=mode,
        questions=n,
        accuracy=round(sum(verdicts) / n, 4) if n else 0.0,
        mean_latency_s=round(sum(latencies) / n, 4) if n else 0.0,
        total_tokens=tokens,
    )


async def run_mode(
    mode: str,
    *,
    agent: ModelClient,
    judge: ModelClient,
    store: ApexVectorStore,
    embedder: EmbeddingServiceLike,
    knowledge_base_id: UUID,
    k: int = 5,
) -> ModeReport:
    """Per question: tool call (0 or 1 model calls) + the agent's final answer call, then judge.

    Tokens/latency cover the tool and agent calls only (``agent.usage()``), not the judge.
    """
    retriever = KnowledgeBaseRetriever(
        vector_store=store,
        embedding_model=embedder.embedding_model,
        knowledge_base_id=knowledge_base_id,
    )
    chain = AnswerChain(client=agent, retriever=retriever, k=k)
    tool = await RAGToolService(None, store).create_rag_tool_function(  # type: ignore[arg-type]
        chain, "eval", None, mode
    )
    verdicts: list[bool] = []
    latencies: list[float] = []
    for question, source, index in QUESTIONS:
        started = time.perf_counter()
        tool_output = await tool(KnowledgeBaseSearchParams(query=question))
        final = await agent.complete(
            [ChatMessage(role="user", content=AGENT_PROMPT.format(tool_output=tool_output, question=question))]
        )
        latencies.append(time.perf_counter() - started)
        verdict = await judge.complete(
            [ChatMessage(
                role="user",
                content=JUDGE_PROMPT.format(
                    gold=gold_text(source, index), question=question, answer=final.text
                ),
            )],
            temperature=0.0,
        )
        verdicts.append(is_yes(verdict.text))
    return summarize_mode(mode, verdicts, latencies, agent.usage().total_tokens or 0)


async def compare(
    store: ApexVectorStore,
    embedder: EmbeddingServiceLike,
    agent_spec: ModelSpec,
    judge_spec: ModelSpec,
    knowledge_base_id: UUID,
) -> dict[str, Any]:
    """Run both modes; a fresh agent client per mode so usage is not shared."""
    from apex.runtime.factory import build_runtime

    runtime = build_runtime()
    await ingest(store, embedder, knowledge_base_id)
    reports: dict[str, Any] = {}
    async with runtime.client(judge_spec) as judge:
        for mode in RAG_MODES:
            async with runtime.client(agent_spec) as agent:
                report = await run_mode(
                    mode, agent=agent, judge=judge, store=store, embedder=embedder,
                    knowledge_base_id=knowledge_base_id,
                )
            reports[mode] = report.__dict__
    return reports
