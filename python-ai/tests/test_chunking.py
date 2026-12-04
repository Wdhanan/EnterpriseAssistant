import pytest

from knowledge_ai.services.chunking import chunk_pages


def test_chunker_keeps_sentence_boundaries_and_overlaps_whole_sentences() -> None:
    chunks = chunk_pages(
        [(1, "Sentence one. Sentence two. Sentence three.")],
        max_chars=30,
        overlap_chars=12,
    )

    assert len(chunks) == 2
    assert [chunk.chunk_index for chunk in chunks] == [0, 1]
    assert all(len(chunk.text) <= 30 for chunk in chunks)
    assert chunks[0].text == "Sentence one. Sentence two."
    assert chunks[1].text == "Sentence two. Sentence three."
    assert chunks[0].source_pages == [1]
    assert chunks[1].source_pages == [1]


def test_chunker_preserves_paragraphs_and_page_sources() -> None:
    chunks = chunk_pages(
        [
            (1, "First page paragraph."),
            (2, "Second page paragraph."),
        ],
        max_chars=100,
        overlap_chars=10,
    )

    assert len(chunks) == 1
    assert chunks[0].text == "First page paragraph.\n\nSecond page paragraph."
    assert chunks[0].source_pages == [1, 2]


def test_chunker_splits_sentences_larger_than_the_chunk_limit() -> None:
    chunks = chunk_pages(
        [(1, "word " * 20)],
        max_chars=16,
        overlap_chars=0,
    )

    assert len(chunks) > 1
    assert all(0 < len(chunk.text) <= 16 for chunk in chunks)
    assert all(chunk.source_pages == [1] for chunk in chunks)


@pytest.mark.parametrize(
    ("max_chars", "overlap_chars"),
    [(0, 0), (10, -1), (10, 10)],
)
def test_chunker_rejects_invalid_size_settings(
    max_chars: int,
    overlap_chars: int,
) -> None:
    with pytest.raises(ValueError):
        chunk_pages(
            [(1, "Some text.")],
            max_chars=max_chars,
            overlap_chars=overlap_chars,
        )
