"""Tests for the knowledge retrieval FastMCP server, offline (see conftest.py)."""

from types import SimpleNamespace

import pytest
from fastmcp import Client
from fastmcp.utilities.tests import asgi_client

from services.knowledge import server as knowledge_server
from services.knowledge.server import mcp, search_clinic_docs
from shared.auth import create_token

SECRET = "knowledge-test-secret-at-least-32-bytes!!"
OTHER_SECRET = "a-different-secret-that-is-also-32-bytes"


@pytest.fixture(autouse=True)
def set_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", SECRET)


def docs_token(scopes: list[str] | None = None) -> str:
    return create_token(sub="user-a", email="alice@example.com", scopes=scopes or ["docs:read"])


BAD_TOKENS = {
    "missing": lambda: None,
    "malformed": lambda: "not-a-jwt",
    "bad_signature": lambda: create_token("user-a", "a@example.com", secret=OTHER_SECRET),
    "expired": lambda: create_token("user-a", "a@example.com", exp_seconds=-60),
    "missing_scope": lambda: docs_token(scopes=["appointments:read"]),
}


@pytest.mark.parametrize("kind", BAD_TOKENS)
def test_search_rejects_bad_tokens(kind: str) -> None:
    result = search_clinic_docs("Where can I park?", token=BAD_TOKENS[kind]())

    assert result == {"error": "unauthorized"}


def test_direct_call_without_token_argument_is_unauthorized() -> None:
    assert search_clinic_docs("Where can I park?") == {"error": "unauthorized"}


def test_skin_question_returns_chunks_from_the_doctors_pdf() -> None:
    results = search_clinic_docs("Which doctor sees skin problems?", token=docs_token())

    assert len(results) == 3
    assert results[0]["source"] == "doctors.pdf"
    assert "Dr. Sarah Smith" in results[0]["text"]


def test_results_have_text_source_and_score_only() -> None:
    results = search_clinic_docs("What are the pharmacy opening hours?", token=docs_token())

    for result in results:
        assert result.keys() == {"text", "source", "score"}
        assert isinstance(result["score"], float)
    assert [r["score"] for r in results] == sorted((r["score"] for r in results), reverse=True)


def test_top_k_limits_the_number_of_results() -> None:
    assert len(search_clinic_docs("cancel appointment", top_k=1, token=docs_token())) == 1
    assert len(search_clinic_docs("cancel appointment", top_k=5, token=docs_token())) == 5


def test_top_k_below_one_is_an_error() -> None:
    assert search_clinic_docs("parking", top_k=0, token=docs_token()) == {
        "error": "top_k must be at least 1"
    }


def test_top_k_above_the_maximum_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    class RecordingQdrantClient:
        """Stands in for Qdrant and remembers the limit it was asked for."""

        def __init__(self) -> None:
            self.limits: list[int] = []

        def query_points(
            self, collection_name: str, query: list[float], limit: int
        ) -> SimpleNamespace:
            self.limits.append(limit)
            return SimpleNamespace(points=[])

    client = RecordingQdrantClient()
    monkeypatch.setattr(knowledge_server, "get_qdrant_client", lambda: client)

    assert search_clinic_docs("parking", top_k=1000, token=docs_token()) == []
    assert client.limits == [knowledge_server.MAX_TOP_K]


def test_embedding_failure_returns_error_not_made_up_documents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_embed_query(query: str) -> list[float]:
        raise ConnectionError("OpenAI is unreachable")

    monkeypatch.setattr(knowledge_server, "embed_query", failing_embed_query)

    result = search_clinic_docs("Where can I park?", token=docs_token())

    assert result == {"error": "clinic document search is unavailable"}


def test_qdrant_failure_returns_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_qdrant_client() -> None:
        raise ConnectionError("Qdrant is unreachable")

    monkeypatch.setattr(knowledge_server, "get_qdrant_client", failing_qdrant_client)

    result = search_clinic_docs("Where can I park?", token=docs_token())

    assert result == {"error": "clinic document search is unavailable"}


def test_constants_match_the_issue() -> None:
    assert knowledge_server.COLLECTION_NAME == "clinic_docs"
    assert knowledge_server.EMBEDDING_MODEL == "text-embedding-3-small"
    assert knowledge_server.DEFAULT_QDRANT_URL == "http://qdrant:6333"
    assert knowledge_server.DEFAULT_PORT == 8004


async def test_mcp_tool_has_issue_signature_and_no_token_argument() -> None:
    async with Client(mcp) as client:
        tools = await client.list_tools()

    assert [tool.name for tool in tools] == ["search_clinic_docs"]
    schema = tools[0].input_schema
    assert schema["properties"].keys() == {"query", "top_k"}
    assert schema["properties"]["top_k"]["default"] == 3
    assert schema["required"] == ["query"]


async def test_http_call_reads_token_from_authorization_header() -> None:
    async with asgi_client(mcp, auth=docs_token()) as client:
        result = await client.call_tool(
            "search_clinic_docs", {"query": "Which doctor sees skin problems?", "top_k": 2}
        )

    assert len(result.data) == 2
    assert result.data[0]["source"] == "doctors.pdf"


async def test_http_call_without_authorization_header_is_unauthorized() -> None:
    async with asgi_client(mcp) as client:
        result = await client.call_tool("search_clinic_docs", {"query": "parking"})

    assert result.data == {"error": "unauthorized"}
