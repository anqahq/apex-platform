"""LLM-based metadata filter extractor for self-querying RAG."""

import json
import logging
from dataclasses import dataclass, field

from conduit.core.protocols import ChatModel
from conduit.schema.messages import Message

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You are a metadata filter extractor. Given a user query, extract any structured "
    "metadata filters present (e.g. department, year, category, author, status) and "
    "return a cleaned version of the query without those filter terms.\n\n"
    "Respond ONLY with valid JSON in this exact format:\n"
    '{"filters": {"key": "value"}, "query": "cleaned query text"}\n\n'
    "Rules:\n"
    "- Only extract metadata that is explicitly or clearly implied in the query.\n"
    "- Use lowercase snake_case keys (e.g. department, year, category).\n"
    "- If no metadata filters can be extracted, return {\"filters\": {}, \"query\": <original query>}.\n"
    "- Never invent filters that are not present in the query."
)


@dataclass
class ParsedQuery:
    filters: dict = field(default_factory=dict)
    query: str = ""


class QueryParser:
    """Extracts metadata filters from a user query using an LLM."""

    def __init__(self, model: ChatModel) -> None:
        self._model = model

    async def parse(self, query: str) -> ParsedQuery:
        """Extract metadata filters and cleaned query from user input.

        Returns a ParsedQuery with filters dict and cleaned query string.
        Falls back to (no filters, original query) on any error.
        """
        try:
            response = await self._model.chat(
                [
                    Message(role="system", content=_SYSTEM_PROMPT),
                    Message(role="user", content=query),
                ]
            )
            raw = response.extract_content().strip()
            # Strip markdown code fences if present
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            data = json.loads(raw)
            filters = data.get("filters") or {}
            cleaned = data.get("query") or query
            if not isinstance(filters, dict):
                filters = {}
            return ParsedQuery(filters={str(k): str(v) for k, v in filters.items()}, query=cleaned)
        except Exception as exc:
            logger.debug("QueryParser failed, falling back to unfiltered search: %s", exc)
            return ParsedQuery(filters={}, query=query)
