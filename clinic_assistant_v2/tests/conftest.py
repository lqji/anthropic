"""Shared fixtures: fresh appointment data and an offline knowledge base for every test.

No test may reach OpenAI or a Qdrant server, so the knowledge server's two seams
(embed_query and get_qdrant_client) are replaced with a deterministic fake
embedder and an in-memory Qdrant filled from the real clinic PDFs.
"""

import zlib
from collections.abc import Iterator

import pytest
from qdrant_client import QdrantClient

from ingestion.ingest import EMBEDDING_SIZE, PDF_FOLDER, Embedder, ingest_pdfs
from services.appointments import server as appointments_server
from services.knowledge import server as knowledge_server


def fake_embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed each text as word counts hashed into EMBEDDING_SIZE slots.

    Texts that share words get similar vectors, which is enough to make
    "skin problems" find the dermatology chunk without calling OpenAI.
    """
    vectors = []
    for text in texts:
        vector = [0.0] * EMBEDDING_SIZE
        for word in text.lower().split():
            vector[zlib.crc32(word.strip(".,:;()?").encode()) % EMBEDDING_SIZE] += 1.0
        vectors.append(vector)
    return vectors


def fake_embed_query(query: str) -> list[float]:
    """Embed one question with the fake embedder."""
    return fake_embed_texts([query])[0]


@pytest.fixture
def fake_embedder() -> Embedder:
    """The fake embedder, for tests that run ingestion themselves."""
    return fake_embed_texts


@pytest.fixture(scope="session")
def clinic_docs_client() -> Iterator[QdrantClient]:
    """In-memory Qdrant holding the three clinic PDFs, ingested once per test run."""
    client = QdrantClient(":memory:")
    ingest_pdfs(PDF_FOLDER, client, fake_embed_texts)
    yield client
    client.close()


@pytest.fixture(autouse=True)
def offline_knowledge_base(
    monkeypatch: pytest.MonkeyPatch, clinic_docs_client: QdrantClient
) -> None:
    """Point the knowledge server at the in-memory Qdrant and the fake embedder."""
    monkeypatch.setattr(knowledge_server, "embed_query", fake_embed_query)
    monkeypatch.setattr(knowledge_server, "get_qdrant_client", lambda: clinic_docs_client)


@pytest.fixture(autouse=True)
def fresh_appointments() -> None:
    """Start every test from the seeded appointments only."""
    appointments_server.reset_appointments()
