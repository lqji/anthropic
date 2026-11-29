"""Load the clinic PDFs into the Qdrant collection searched by the knowledge server.

For every PDF in ingestion/pdfs/: read the text, cut it into overlapping chunks,
embed all chunks of the file in one OpenAI call with text-embedding-3-small, and
upsert them into the Qdrant collection `clinic_docs` with payload
{"source": "<file>.pdf", "text": "<chunk>"}.

Running it again does not add duplicates: each point ID is derived from the file
name and chunk number, so the new points overwrite the old ones, and any points
left over from a longer, older version of the file are removed afterwards. Run
from clinic_assistant_v2/ while Qdrant is up:

    OPENAI_API_KEY=... uv run python ingestion/ingest.py
"""

from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

from openai import OpenAI
from pypdf import PdfReader
from qdrant_client import QdrantClient, models

PDF_FOLDER = Path(__file__).parent / "pdfs"
CHUNK_SIZE = 500
CHUNK_OVERLAP = 100
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_SIZE = 1536
COLLECTION_NAME = "clinic_docs"
DEFAULT_QDRANT_URL = "http://localhost:6333"
OPENAI_TIMEOUT_SECONDS = 30.0
QDRANT_TIMEOUT_SECONDS = 10
# Fixed namespace, so the same file name and chunk number always give the same point ID.
POINT_ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "clinic_assistant_v2/clinic_docs")

Embedder = Callable[[list[str]], list[list[float]]]


def load_pdf_text(path: Path) -> str:
    """Return the text of all pages of a PDF as one string."""
    reader = PdfReader(path)
    page_texts = []
    for page in reader.pages:
        page_texts.append(page.extract_text())
    return "\n".join(page_texts)


def split_into_chunks(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Cut the text into chunks of chunk_size characters.

    Each chunk starts with the last `overlap` characters of the previous one.
    """
    chunks = []
    step = chunk_size - overlap
    for start in range(0, len(text), step):
        chunks.append(text[start : start + chunk_size])
        # This chunk already reached the end of the text, so stop here.
        if start + chunk_size >= len(text):
            break
    return chunks


def embed_texts(chunks: list[str]) -> list[list[float]]:
    """Return one embedding vector per chunk, in the same order, from one API call."""
    # OpenAI() reads OPENAI_API_KEY from the environment.
    client = OpenAI(timeout=OPENAI_TIMEOUT_SECONDS)
    response = client.embeddings.create(model=EMBEDDING_MODEL, input=chunks)
    vectors = []
    for item in response.data:
        vectors.append(item.embedding)
    return vectors


def make_point_id(source: str, chunk_index: int) -> str:
    """Return the same UUID every time for the same file name and chunk number."""
    return str(uuid.uuid5(POINT_ID_NAMESPACE, f"{source}:{chunk_index}"))


def ensure_collection(client: QdrantClient) -> None:
    """Create the clinic_docs collection (cosine distance) if it does not exist yet."""
    if not client.collection_exists(COLLECTION_NAME):
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(
                size=EMBEDDING_SIZE, distance=models.Distance.COSINE
            ),
        )


def store_chunks(
    client: QdrantClient, chunks: list[str], vectors: list[list[float]], source: str
) -> None:
    """Replace the stored points of one file with these chunks and vectors.

    The new points are upserted first; the same file name and chunk number give
    the same ID, so they overwrite the old points. Only then are the file's other
    points deleted: chunks left over from a longer, older version of the PDF. If
    the upsert fails, nothing has been deleted and the old chunks stay searchable.
    """
    points = []
    for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
        points.append(
            models.PointStruct(
                id=make_point_id(source, index),
                vector=vector,
                payload={"source": source, "text": chunk},
            )
        )
    client.upsert(collection_name=COLLECTION_NAME, points=points)

    new_ids = [point.id for point in points]
    client.delete(
        collection_name=COLLECTION_NAME,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[models.FieldCondition(key="source", match=models.MatchValue(value=source))],
                must_not=[models.HasIdCondition(has_id=new_ids)],
            )
        ),
    )


def ingest_pdfs(pdf_folder: Path, client: QdrantClient, embed: Embedder) -> None:
    """Load, chunk, embed and store every PDF in pdf_folder, printing one line per file."""
    ensure_collection(client)
    for pdf_path in sorted(pdf_folder.glob("*.pdf")):
        chunks = split_into_chunks(load_pdf_text(pdf_path), CHUNK_SIZE, CHUNK_OVERLAP)
        if not chunks:
            raise ValueError(f"{pdf_path.name} has no extractable text")
        vectors = embed(chunks)
        store_chunks(client, chunks, vectors, pdf_path.name)
        print(f"{pdf_path.name}: {len(chunks)} chunks stored")


def main() -> None:
    """Ingest PDF_FOLDER into the Qdrant server at QDRANT_URL using OpenAI embeddings."""
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set: export it before running ingest.py.")
    qdrant_url = os.environ.get("QDRANT_URL", DEFAULT_QDRANT_URL)
    client = QdrantClient(url=qdrant_url, timeout=QDRANT_TIMEOUT_SECONDS)
    ingest_pdfs(PDF_FOLDER, client, embed_texts)


if __name__ == "__main__":
    main()
