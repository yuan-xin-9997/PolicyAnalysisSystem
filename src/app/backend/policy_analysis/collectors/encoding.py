"""Decode archived HTML and XML without replacing invalid bytes."""

from __future__ import annotations

import codecs
import re

_CHARSET = re.compile(r"""\bcharset\s*=\s*['"]?\s*([a-z0-9._-]+)""", re.IGNORECASE)
_HTML_META = re.compile(rb"<meta\b[^>]*>", re.IGNORECASE)
_XML_DECLARATION = re.compile(rb"""^\s*<\?xml\b[^>]*\bencoding\s*=\s*['"]([a-z0-9._-]+)""", re.IGNORECASE)
_BAD_CHARACTER = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffd]")
_GBK_PRIVATE_USE = re.compile(r"[\ue000-\ue864]")
_WINDOWS_MOJIBAKE = re.compile(r"[äåæçèé][\xa0-\xbf€ŒœŠšŸŽž‘’‡•™…–—]{2}|[ÃÂ][\xa0-\xbf]")
_BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def has_corrupted_text(value: str) -> bool:
    """Flag irreversible replacement and common Chinese mojibake signatures."""
    return (
        _BAD_CHARACTER.search(value) is not None
        or len(_GBK_PRIVATE_USE.findall(value)) >= 2
        or len(_WINDOWS_MOJIBAKE.findall(value)) >= 3
    )


def decode_document(body: bytes, content_type: str) -> str:
    for bom, encoding in _BOMS:
        if body.startswith(bom):
            return _require_readable(body.decode(encoding))

    # Browser artifacts are UTF-8 DOM snapshots and can still carry the
    # original page's HTTP and HTML charset declarations.
    try:
        utf8 = body.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        return _require_readable(utf8)

    head = body[:8192]
    xml = _XML_DECLARATION.search(head)
    meta = next(
        (
            match.group(1)
            for tag in _HTML_META.findall(head)
            if (match := _CHARSET.search(tag.decode("ascii", errors="ignore")))
        ),
        None,
    )
    header = _CHARSET.search(content_type)
    declared = (
        xml.group(1).decode("ascii") if xml else None,
        meta,
        header.group(1) if header else None,
        "gb18030",
    )
    for encoding in dict.fromkeys(value.lower() for value in declared if value):
        # These labels on Chinese websites are often used interchangeably.
        if encoding in {"gb2312", "gbk", "gb_2312-80", "x-gbk"}:
            encoding = "gb18030"
        try:
            return _require_readable(body.decode(encoding))
        except (LookupError, ValueError):
            continue
    raise ValueError("document text encoding invalid")


def _require_readable(value: str) -> str:
    if has_corrupted_text(value):
        raise ValueError("document text encoding invalid")
    return value
