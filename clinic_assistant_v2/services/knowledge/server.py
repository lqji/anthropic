"""Clinic knowledge retrieval FastMCP server (port 8004).

Embeds a question with OpenAI and returns the closest clinic document chunks
from the Qdrant collection that ingestion/ingest.py fills.
"""

from __future__ import annotations

import functools
import logging
import os
from typing import TYPE_CHECKING, Any

from fastmcp import FastMCP
from fastmcp.dependencies import Depends
from fastmcp.server.dependencies import get_http_headers

from shared.auth import verify_token

if TYPE_CHECKING:
    from openai import OpenAI
    from qdrant_client import QdrantClient

SERVER_NAME = "Knowledge Retrieval MCP"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8004
DOCS_SCOPE = "docs:read"
COLLECTION_NAME = "clinic_docs"
EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_QDRANT_URL = "http://qdrant:6333"
MAX_TOP_K = 20
OPENAI_TIMEOUT_SECONDS = 10.0
OPENAI_MAX_RETRIES = 1
QDRANT_TIMEOUT_SECONDS = 5

logger = logging.getLogger(__name__)

mcp = FastMCP(SERVER_NAME)


def request_authorization() -> str | None:
    """Return the Authorization header of the current MCP HTTP request, or None.

    FastMCP drops the Authorization header by default, so it is asked for by name.
    """
    return get_http_headers(include={"authorization"}).get("authorization")


def authorize(token: object, scope: str) -> dict[str, Any]:
    """Return the verified JWT claims, or {"error": "unauthorized"}.

    A direct Python call that leaves `token` out receives FastMCP's Depends
    placeholder instead of a string, so anything that is not a string counts
    as a missing token.
    """
    if not isinstance(token, str):
        return {"error": "unauthorized"}
    return verify_token(token, required_scope=scope)


# openai and qdrant_client are imported inside the two client functions below:
# the gateway imports this module for its in-process fallback, and the gateway
# image does not install those packages.


@functools.cache
def get_openai_client() -> OpenAI:
    """Create the OpenAI client once; it reads OPENAI_API_KEY from the environment."""
    from openai import OpenAI

    return OpenAI(timeout=OPENAI_TIMEOUT_SECONDS, max_retries=OPENAI_MAX_RETRIES)


@functools.cache
def get_qdrant_client() -> QdrantClient:
    """Create the Qdrant client once, for QDRANT_URL (the compose service by default)."""
    from qdrant_client import QdrantClient

    return QdrantClient(
        url=os.environ.get("QDRANT_URL", DEFAULT_QDRANT_URL), timeout=QDRANT_TIMEOUT_SECONDS
    )


def embed_query(query: str) -> list[float]:
    """Embed the question with the same model ingest.py used for the chunks."""
    response = get_openai_client().embeddings.create(model=EMBEDDING_MODEL, input=[query])
    return response.data[0].embedding


@mcp.tool()
def search_clinic_docs(
    query: str,
    top_k: int = 3,
    token: str | None = Depends(request_authorization),
) -> list[dict[str, Any]] | dict[str, str]:
    """Search the clinic's doctors, facilities and policies documents.

    Args:
        query: The patient's question, for example "Which doctor sees skin problems?".
        top_k: How many matching chunks to return (at least 1; capped at 20).
    """
    claims = authorize(token, DOCS_SCOPE)
    if "error" in claims:
        return {"error": "unauthorized"}
    if top_k < 1:
        return {"error": "top_k must be at least 1"}

    try:
        query_vector = embed_query(query)
        response = get_qdrant_client().query_points(
            collection_name=COLLECTION_NAME, query=query_vector, limit=min(top_k, MAX_TOP_K)
        )
    except Exception:
        # OpenAI or Qdrant is down, misconfigured or slow: log it, never invent an answer.
        logger.warning("Clinic document search failed", exc_info=True)
        return {"error": "clinic document search is unavailable"}

    results: list[dict[str, Any]] = []
    for point in response.points:
        payload = point.payload or {}
        results.append(
            {
                "text": payload.get("text", ""),
                "source": payload.get("source", ""),
                "score": point.score,
            }
        )
    return results


if __name__ == "__main__":
    mcp.run(
        transport="http",
        host=os.environ.get("HOST", DEFAULT_HOST),
        port=int(os.environ.get("PORT", str(DEFAULT_PORT))),
    )
