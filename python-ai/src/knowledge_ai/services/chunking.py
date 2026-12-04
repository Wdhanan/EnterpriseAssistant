import re
from dataclasses import dataclass
from collections.abc import Sequence

DEFAULT_MAX_CHUNK_CHARS = 1800
DEFAULT_OVERLAP_CHARS = 250


@dataclass(frozen=True)
class TextChunk:
    chunk_index: int
    text: str
    source_pages: list[int]


@dataclass(frozen=True)
class _TextUnit:
    text: str
    page_number: int
    separator_before: str


def _split_long_sentence(sentence: str, max_chars: int) -> list[str]:
    fragments: list[str] = []
    current_words: list[str] = []
    current_length = 0

    for word in sentence.split():
        if len(word) > max_chars:
            if current_words:
                fragments.append(" ".join(current_words))
                current_words = []
                current_length = 0
            fragments.extend(
                word[start : start + max_chars]
                for start in range(0, len(word), max_chars)
            )
            continue

        added_length = len(word) + (1 if current_words else 0)
        if current_words and current_length + added_length > max_chars:
            fragments.append(" ".join(current_words))
            current_words = [word]
            current_length = len(word)
        else:
            current_words.append(word)
            current_length += added_length

    if current_words:
        fragments.append(" ".join(current_words))
    return fragments


def _page_units(
    page_number: int,
    text: str,
    max_chars: int,
    has_previous_unit: bool,
) -> list[_TextUnit]:
    units: list[_TextUnit] = []
    paragraphs = re.split(r"\n\s*\n", text.strip())

    for paragraph in paragraphs:
        normalized_paragraph = re.sub(r"\s+", " ", paragraph).strip()
        if not normalized_paragraph:
            continue

        sentences = re.split(r"(?<=[.!?])\s+", normalized_paragraph)
        for sentence_index, sentence in enumerate(sentences):
            if not sentence:
                continue
            fragments = _split_long_sentence(sentence, max_chars)
            for fragment_index, fragment in enumerate(fragments):
                if not units and not has_previous_unit:
                    separator = ""
                elif sentence_index == 0 and fragment_index == 0:
                    separator = "\n\n"
                else:
                    separator = " "
                units.append(
                    _TextUnit(
                        text=fragment,
                        page_number=page_number,
                        separator_before=separator,
                    )
                )
    return units


def _render(units: Sequence[_TextUnit]) -> str:
    if not units:
        return ""
    return units[0].text + "".join(
        unit.separator_before + unit.text for unit in units[1:]
    )


def _overlap_suffix(
    units: Sequence[_TextUnit],
    overlap_chars: int,
) -> list[_TextUnit]:
    if overlap_chars == 0:
        return []

    suffix: list[_TextUnit] = []
    for unit in reversed(units):
        suffix.insert(0, unit)
        if len(_render(suffix)) >= overlap_chars:
            break
    return suffix


def chunk_pages(
    pages: Sequence[tuple[int, str]],
    *,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[TextChunk]:
    if max_chars <= 0:
        raise ValueError("max_chars must be greater than zero.")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be between zero and max_chars.")

    units: list[_TextUnit] = []
    for page_number, text in pages:
        if page_number < 1:
            raise ValueError("Page numbers must be positive.")
        page_units = _page_units(
            page_number,
            text,
            max_chars,
            has_previous_unit=bool(units),
        )
        units.extend(page_units)

    chunks: list[TextChunk] = []
    current_units: list[_TextUnit] = []

    def append_chunk(chunk_units: Sequence[_TextUnit]) -> None:
        chunk_text = _render(chunk_units)
        if not chunk_text:
            return
        source_pages = list(dict.fromkeys(unit.page_number for unit in chunk_units))
        chunks.append(
            TextChunk(
                chunk_index=len(chunks),
                text=chunk_text,
                source_pages=source_pages,
            )
        )

    for unit in units:
        if current_units and len(_render([*current_units, unit])) > max_chars:
            append_chunk(current_units)
            current_units = _overlap_suffix(current_units, overlap_chars)
            if current_units and len(_render([*current_units, unit])) > max_chars:
                current_units = []
        current_units.append(unit)

    append_chunk(current_units)
    return chunks
