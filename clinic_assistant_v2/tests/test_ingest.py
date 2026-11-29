"""Tests for ingestion/ingest.py, using the fake embedder and an in-memory Qdrant."""

from pathlib import Path

import pytest
from pypdf import PdfWriter
from qdrant_client import QdrantClient, models

from ingestion import ingest
from ingestion.ingest import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    COLLECTION_NAME,
    PDF_FOLDER,
    Embedder,
    ensure_collection,
    ingest_pdfs,
    load_pdf_text,
    make_point_id,
    split_into_chunks,
    store_chunks,
)

PDF_NAMES = ["doctors.pdf", "facilities.pdf", "policies.pdf"]


def stored_points(client: QdrantClient) -> list[models.Record]:
    points, _ = client.scroll(COLLECTION_NAME, limit=100)
    return points


def test_the_three_clinic_pdfs_have_extractable_text() -> None:
    assert sorted(path.name for path in PDF_FOLDER.glob("*.pdf")) == PDF_NAMES
    assert "Dr. Sarah Smith - Dermatology" in load_pdf_text(PDF_FOLDER / "doctors.pdf")
    assert "Parking" in load_pdf_text(PDF_FOLDER / "facilities.pdf")
    assert "24 hours" in load_pdf_text(PDF_FOLDER / "policies.pdf")


def test_split_into_chunks_overlaps_and_covers_the_text() -> None:
    text = "abcdefghij" * 12  # 120 characters

    chunks = split_into_chunks(text, chunk_size=50, overlap=10)

    assert [len(chunk) for chunk in chunks] == [50, 50, 40]
    assert chunks[1][:10] == chunks[0][-10:]
    assert chunks[-1].endswith(text[-10:])


def test_point_ids_are_stable_and_unique() -> None:
    assert make_point_id("doctors.pdf", 0) == make_point_id("doctors.pdf", 0)
    assert make_point_id("doctors.pdf", 0) != make_point_id("doctors.pdf", 1)
    assert make_point_id("doctors.pdf", 0) != make_point_id("policies.pdf", 0)


def test_ingest_prints_one_line_per_pdf(
    capsys: pytest.CaptureFixture[str], fake_embedder: Embedder
) -> None:
    ingest_pdfs(PDF_FOLDER, QdrantClient(":memory:"), fake_embedder)

    expected = []
    for name in PDF_NAMES:
        chunks = split_into_chunks(load_pdf_text(PDF_FOLDER / name), CHUNK_SIZE, CHUNK_OVERLAP)
        expected.append(f"{name}: {len(chunks)} chunks stored")
    assert capsys.readouterr().out.splitlines() == expected


def test_payload_is_exactly_source_and_text(fake_embedder: Embedder) -> None:
    client = QdrantClient(":memory:")

    ingest_pdfs(PDF_FOLDER, client, fake_embedder)

    points = stored_points(client)
    assert {point.payload["source"] for point in points} == set(PDF_NAMES)
    for point in points:
        assert point.payload.keys() == {"source", "text"}
        assert point.payload["text"]


def test_running_twice_keeps_the_same_points(fake_embedder: Embedder) -> None:
    client = QdrantClient(":memory:")

    ingest_pdfs(PDF_FOLDER, client, fake_embedder)
    first_ids = sorted(str(point.id) for point in stored_points(client))
    ingest_pdfs(PDF_FOLDER, client, fake_embedder)
    second_ids = sorted(str(point.id) for point in stored_points(client))

    assert client.count(COLLECTION_NAME).count == len(first_ids)
    assert second_ids == first_ids


def test_storing_fewer_chunks_removes_only_that_files_old_chunks(
    fake_embedder: Embedder,
) -> None:
    client = QdrantClient(":memory:")
    ensure_collection(client)
    store_chunks(client, ["doctors text"], fake_embedder(["doctors text"]), "doctors.pdf")
    old_chunks = ["old rule one", "old rule two", "old rule three"]
    store_chunks(client, old_chunks, fake_embedder(old_chunks), "policies.pdf")

    store_chunks(client, ["new rule"], fake_embedder(["new rule"]), "policies.pdf")

    texts = sorted(point.payload["text"] for point in stored_points(client))
    assert texts == ["doctors text", "new rule"]


def test_failed_upsert_keeps_the_old_chunks(
    monkeypatch: pytest.MonkeyPatch, fake_embedder: Embedder
) -> None:
    client = QdrantClient(":memory:")
    ensure_collection(client)
    old_chunks = ["old rule one", "old rule two"]
    store_chunks(client, old_chunks, fake_embedder(old_chunks), "policies.pdf")

    def failing_upsert(**kwargs: object) -> None:
        raise ConnectionError("Qdrant went away")

    monkeypatch.setattr(client, "upsert", failing_upsert)

    with pytest.raises(ConnectionError):
        store_chunks(client, ["new rule"], fake_embedder(["new rule"]), "policies.pdf")

    texts = sorted(point.payload["text"] for point in stored_points(client))
    assert texts == old_chunks


def test_pdf_without_text_is_an_error(tmp_path: Path, fake_embedder: Embedder) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.write(tmp_path / "blank.pdf")

    with pytest.raises(ValueError, match="blank.pdf has no extractable text"):
        ingest_pdfs(tmp_path, QdrantClient(":memory:"), fake_embedder)


def test_main_fails_fast_without_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(SystemExit, match="OPENAI_API_KEY is not set"):
        ingest.main()
