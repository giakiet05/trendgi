"""Normalize text safely without rewriting meaning (ported from the BERTopic notebook)."""

from __future__ import annotations

import re
import unicodedata
from html.parser import HTMLParser

_BLOCK_START = frozenset({"p", "div", "br", "li", "h1", "h2", "h3", "section", "tr"})
_BLOCK_END = frozenset({"p", "div", "li", "h1", "h2", "h3", "section", "tr"})
_HIDDEN = frozenset({"script", "style"})


class _TextHTMLParser(HTMLParser):
    """Collect visible text from declared HTML, dropping script/style and keeping block breaks."""

    def __init__(self) -> None:
        """Initialize empty output fragments and hidden-element depth."""

        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Track hidden elements and add a line break before visible blocks.

        Args:
            tag: Lower-cased tag name.
            attrs: Tag attributes (unused).
        """

        if tag in _HIDDEN:
            self.hidden += 1
        elif tag in _BLOCK_START and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        """Leave hidden elements and add a line break after visible blocks.

        Args:
            tag: Lower-cased tag name.
        """

        if tag in _HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in _BLOCK_END and not self.hidden:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        """Keep text that is not inside script/style.

        Args:
            data: Decoded character data.
        """

        if not self.hidden:
            self.parts.append(data)


def normalize_text(value: str, *, is_html: bool = False) -> str:
    """Return NFC text with normalized whitespace while preserving meaning.

    Keeps Vietnamese diacritics, emoji (including zero-width joiners), numbers,
    negation, URLs and promotional wording. Only Cc control characters other
    than newline/tab are replaced, so emoji joiners (category Cf) survive.

    Args:
        value: Raw text.
        is_html: Parse markup only when the field is explicitly declared HTML.

    Returns:
        Normalized text; empty string when nothing visible remains.
    """

    if is_html:
        parser = _TextHTMLParser()
        parser.feed(value)
        parser.close()
        value = "".join(parser.parts)
    value = unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))
    value = "".join(" " if unicodedata.category(char) == "Cc" and char not in "\n\t" else char for char in value)
    value = "\n".join(" ".join(line.split()) for line in value.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", value).strip()
