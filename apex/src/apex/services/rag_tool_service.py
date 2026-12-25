"""Service for creating and managing RAG tools."""

import json
import logging
from uuid import UUID

from pydantic import BaseModel, Field

from apex.rag import RetrievalResult, VectorRetriever
from apex.runtime import ModelClient, ToolSpec
from apex.runtime.tools import make_tool_spec
from apex.ml.rag.retriever import KnowledgeBaseRetriever, MultiKnowledgeBaseRetriever
from apex.ml.rag.answer_chain import AnswerChain
from apex.ml.rag.embeddings import EmbeddingServiceLike
from apex.ml.rag.query_parser import QueryParser
from apex.storage.vector_store import ApexVectorStore
from apex.models.tool import Tool as ToolModel
from apex.repositories.tool_repository import ToolRepository

logger = logging.getLogger(__name__)

MERGED_KB_TOOL_NAME = "search_knowledge_bases"
RAG_MODES = ("generate", "retrieve")
DEFAULT_RAG_MODE = "generate"


def resolve_rag_mode(config: dict | None) -> str:
    """Per-tool ``rag_mode`` (``generate`` default); unknown values are rejected."""
    mode = (config or {}).get("rag_mode") or DEFAULT_RAG_MODE
    if mode not in RAG_MODES:
        raise ValueError(f"Unsupported rag_mode '{mode}'; expected one of {RAG_MODES}")
    return str(mode)


def passages_payload(results: list[RetrievalResult]) -> str:
    """Structured tool output for ``retrieve`` mode: passages with source metadata and score."""
    passages = [
        {
            "document": r.document.metadata.get("source", "unknown"),
            "chunk_id": r.document.metadata.get("chunk_id", r.document.metadata.get("chunk_index")),
            "score": r.score,
            "content": r.document.content,
        }
        for r in results
    ]
    return json.dumps({"passages": passages})


class KnowledgeBaseSearchParams(BaseModel):
    """Parameters for knowledge base search tool."""

    query: str = Field(description="The question or query to search the knowledge base")


class RAGToolService:
    """Service for creating and managing RAG tools."""

    def __init__(
        self,
        tool_repository: ToolRepository,
        vector_retriever: VectorRetriever | ApexVectorStore,
        client: ModelClient | None = None,
        embedding_service: EmbeddingServiceLike | None = None,
    ):
        """Initialize RAG tool service.

        Args:
            tool_repository: Tool repository instance
            vector_retriever: Retriever (or vector store wrapper) for RAG
            client: Optional runtime ModelClient for the RAG generation call (can be provided at call time)
            embedding_service: Optional embedding service (used to build KB-scoped retrievers at runtime)
        """
        self.tool_repository = tool_repository
        self.vector_retriever = vector_retriever
        self.client = client
        self.embedding_service = embedding_service

    def _get_retriever_for_tool(self, tool_model: ToolModel) -> VectorRetriever:
        """Resolve the correct retriever for a specific tool."""
        # If we were constructed with a KnowledgeBaseRetriever (or any VectorRetriever),
        # just use it as-is.
        if isinstance(self.vector_retriever, VectorRetriever):
            return self.vector_retriever

        # Otherwise we expect an ApexVectorStore and (optionally) an EmbeddingService
        # so we can build a KB-scoped retriever at runtime.
        if isinstance(self.vector_retriever, ApexVectorStore) and self.embedding_service:
            return KnowledgeBaseRetriever(
                vector_store=self.vector_retriever,
                embedding_model=self.embedding_service.embedding_model,
                knowledge_base_id=tool_model.knowledge_base_id,
            )

        raise ValueError("RAGToolService is missing a usable retriever configuration")

    def _get_multi_retriever(self, knowledge_base_ids: list[UUID]) -> VectorRetriever:
        if isinstance(self.vector_retriever, ApexVectorStore) and self.embedding_service:
            return MultiKnowledgeBaseRetriever(
                vector_store=self.vector_retriever,
                embedding_model=self.embedding_service.embedding_model,
                knowledge_base_ids=knowledge_base_ids,
            )
        raise ValueError("Merged KB RAG requires ApexVectorStore and EmbeddingService")

    def _get_default_rag_template(self) -> str:
        """Get default RAG template.

        Returns:
            Default template string
        """
        return (
            "Use the following information from the knowledge base to answer "
            "the question accurately. If the information is not available, "
            "say so clearly.\n\n"
            "Context:\n{context}\n\n"
            "Question: {question}\n\n"
            "Answer:"
        )

    async def create_rag_tool_function(
        self,
        rag_chain: AnswerChain,
        knowledge_base_name: str,
        query_parser: QueryParser | None = None,
        rag_mode: str = DEFAULT_RAG_MODE,
    ):
        """Create the async function for the RAG tool.

        ``retrieve`` mode returns the passages as JSON and makes no generation call; the optional
        ``QueryParser`` call is kept (it only builds metadata filters).
        """
        async def search_knowledge_base(params: KnowledgeBaseSearchParams) -> str:
            try:
                pre_filters: dict | None = None
                search_query = params.query

                if query_parser is not None:
                    parsed = await query_parser.parse(params.query)
                    pre_filters = parsed.filters or None
                    search_query = parsed.query

                if rag_mode == "retrieve":
                    found = await rag_chain.retriever.retrieve(
                        search_query, k=rag_chain.k, metadata_filters=pre_filters
                    )
                    return passages_payload(found)

                result = await rag_chain(search_query, pre_filters=pre_filters)

                answer = result["answer"]
                sources = [
                    doc.metadata.get("source", "unknown")
                    for doc in result.get("sources", [])
                ]
                unique_sources = list(set(sources))[:3]

                source_text = (
                    f"\n\n[Sources: {', '.join(unique_sources)}]"
                    if unique_sources
                    else ""
                )

                return f"{answer}{source_text}"
            except Exception as e:
                logger.error(f"Error in RAG tool execution: {e}")
                return f"I encountered an error while searching the knowledge base: {str(e)}"

        return search_knowledge_base

    async def create_tool_spec_from_db(
        self,
        tool_model: ToolModel,
        client: ModelClient | None = None,
        self_querying_enabled: bool = False,
    ) -> ToolSpec:
        """Create a runtime ToolSpec from a database tool model."""
        if tool_model.tool_type != "rag":
            raise ValueError(f"Tool type '{tool_model.tool_type}' not supported yet")

        model = client or self.client
        if model is None:
            raise ValueError("No model client provided for RAG tool execution")

        cfg = tool_model.config or {}
        template = cfg.get("rag_template") or self._get_default_rag_template()
        k = cfg.get("rag_k", 5)
        retriever = self._get_retriever_for_tool(tool_model)

        rag_chain = AnswerChain(
            client=model,
            retriever=retriever,
            template=template,
            k=k,
        )

        kb_name = "knowledge base"
        if tool_model.knowledge_base:
            kb_name = tool_model.knowledge_base.name

        query_parser = QueryParser(model) if self_querying_enabled else None
        tool_function = await self.create_rag_tool_function(
            rag_chain, kb_name, query_parser, resolve_rag_mode(cfg)
        )

        return make_tool_spec(
            name=tool_model.name,
            description=tool_model.description,
            parameters=KnowledgeBaseSearchParams,
            fn=tool_function,
        )

    async def create_merged_kb_rag_tool(
        self,
        tool_models: list[ToolModel],
        client: ModelClient | None = None,
        self_querying_enabled: bool = False,
    ) -> ToolSpec:
        """Single RAG tool that retrieves across multiple knowledge bases (merged ranking)."""
        if len(tool_models) < 2:
            raise ValueError("Merged KB RAG requires at least two tool models")

        model = client or self.client
        if model is None:
            raise ValueError("No model client provided for RAG tool execution")

        seen: set[UUID] = set()
        ordered: list[ToolModel] = []
        for tm in tool_models:
            kid = tm.knowledge_base_id
            if kid is not None and kid not in seen:
                seen.add(kid)
                ordered.append(tm)
        if len(ordered) < 2:
            raise ValueError("Merged KB RAG requires at least two distinct knowledge bases")

        kb_ids: list[UUID] = []
        for tm in ordered:
            if tm.knowledge_base_id is None:
                raise ValueError("Tool model missing knowledge_base_id")
            kb_ids.append(tm.knowledge_base_id)

        k = max((tm.config or {}).get("rag_k", 5) for tm in ordered)
        templates = [
            (tm.config or {}).get("rag_template")
            for tm in ordered
            if (tm.config or {}).get("rag_template")
        ]
        template = str(templates[0]) if templates else self._get_default_rag_template()

        retriever = self._get_multi_retriever(kb_ids)
        rag_chain = AnswerChain(
            client=model,
            retriever=retriever,
            template=template,
            k=k,
        )

        labels: list[str] = []
        for tm in ordered:
            if tm.knowledge_base:
                labels.append(tm.knowledge_base.name)
            else:
                labels.append(str(tm.knowledge_base_id))
        kb_label = ", ".join(labels)

        query_parser = QueryParser(model) if self_querying_enabled else None
        modes = [(tm.config or {}).get("rag_mode") for tm in ordered]
        rag_mode = resolve_rag_mode({"rag_mode": next((m for m in modes if m), None)})
        tool_function = await self.create_rag_tool_function(
            rag_chain, kb_label, query_parser, rag_mode
        )

        return make_tool_spec(
            name=MERGED_KB_TOOL_NAME,
            description=(
                "Search across all knowledge bases attached to this assistant: "
                f"{kb_label}. Use for factual questions about internal documents, policies, and reference material."
            ),
            parameters=KnowledgeBaseSearchParams,
            fn=tool_function,
        )
