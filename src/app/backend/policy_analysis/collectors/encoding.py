"""Decode archived HTML and XML without replacing invalid bytes."""

from __future__ import annotations

import codecs
import re

_CHARSET = re.compile(r"""\bcharset\s*=\s*['"]?\s*([a-z0-9._-]+)""", re.IGNORECASE)
_HTML_META = re.compile(rb"<meta\b[^>]*>", re.IGNORECASE)
_XML_DECLARATION = re.compile(rb"""^\s*<\?xml\b[^>]*\bencoding\s*=\s*['"]([a-z0-9._-]+)""", re.IGNORECASE)
_BAD_CHARACTER = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffd]")
_GBK_PRIVATE_USE = re.compile(r"(?<=[\u3400-\u9fff])[\ue000-\ue864](?=[\u3400-\u9fff])")
_CJK_RUN = re.compile(r"[\u3105-\u312f\u31a0-\u31bf\u3220-\u3243\u3400-\u9fff\ue000-\ue864]{4,}")
_HAN_TEXT = re.compile(r"[\u3400-\u9fff]{2,}")
_WINDOWS_MOJIBAKE = re.compile(r"[äåæçèé][\xa0-\xbf€ŒœŠšŸŽž‘’‡•™…–—]{2}|[ÃÂ][\xa0-\xbf]")
_GBK_ALIASES = {"gb2312", "gbk", "gb_2312-80", "x-gbk", "cp936"}
_CHARSET_SCAN_LIMIT = 8192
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
        or any(_looks_like_utf8_as_gbk(match.group()) for match in _CJK_RUN.finditer(value))
    )


def _looks_like_utf8_as_gbk(value: str) -> bool:
    try:
        recovered = value.encode("gb18030").decode("utf-8")
    except UnicodeError:
        return False
    # Require an unambiguous round trip to multiple Han characters.
    return _HAN_TEXT.fullmatch(recovered) is not None


def has_conflicting_charset(value: str, content_type: str, *, browser_snapshot: bool) -> bool:
    """Check whether WebFetch may have used the wrong codec for its JSON body."""
    header = _header_charset(content_type) or "utf-8"
    if browser_snapshot:
        # WebFetch serializes the DOM as UTF-8 but can apply the upstream HTTP
        # charset when converting those bytes to its JSON body.
        return header != "utf-8"
    declared = _document_charset(value[:_CHARSET_SCAN_LIMIT].encode("ascii", errors="replace"))
    return declared is not None and declared != header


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

    declared = (
        _document_charset(body[:_CHARSET_SCAN_LIMIT]),
        _header_charset(content_type),
        "gb18030",
    )
    for encoding in dict.fromkeys(value for value in declared if value):
        try:
            return _require_readable(body.decode(encoding))
        except (LookupError, ValueError):
            continue
    raise ValueError("document text encoding invalid")


def _document_charset(head: bytes) -> str | None:
    xml = _XML_DECLARATION.search(head)
    if xml:
        return _normalize_charset(xml.group(1).decode("ascii"))
    return next(
        (
            _normalize_charset(match.group(1))
            for tag in _HTML_META.findall(head)
            if (match := _CHARSET.search(tag.decode("ascii", errors="ignore")))
        ),
        None,
    )


def _header_charset(content_type: str) -> str | None:
    header = _CHARSET.search(content_type)
    return _normalize_charset(header.group(1)) if header else None


def _normalize_charset(value: str) -> str:
    name = value.lower()
    if name in _GBK_ALIASES:
        return "gb18030"
    try:
        return codecs.lookup(name).name
    except LookupError:
        return name


def _require_readable(value: str) -> str:
    if has_corrupted_text(value):
        raise ValueError("document text encoding invalid")
    return value
