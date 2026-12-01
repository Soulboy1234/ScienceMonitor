"""Explicit legacy reference grammar. Ordinary numbers are never citations."""
from __future__ import annotations

import re

REFERENCE_VERSION = 'explicit-v2'
PREFIX = re.compile(r'(?i)\bPapers?\s*(?=\d|(?:[ivxlc]+|n)\b)|论文\s*(?=\d|[xX]\b)')
NUMBERS = re.compile(r'\d+(?:\s*(?:[,，、/&]|\band\b|\b和\b|[-–—至])\s*\d+)*', re.I)


def explicit_references(text: str) -> tuple[set[int], list[str]]:
    indices: set[int] = set()
    errors: list[str] = []
    for prefix in PREFIX.finditer(str(text or '')):
        rest = text[prefix.end():]
        match = NUMBERS.match(rest)
        if not match:
            errors.append('malformed_reference')
            continue
        token = match.group()
        # A dangling separator or a non-numeric continuation must not be silently ignored.
        if re.match(r'\s*[-–—至,，、/&]', rest[match.end():]):
            errors.append('malformed_reference')
        for part in re.split(r'\s*(?:[,，、/&]|\band\b|\b和\b)\s*', token):
            ends = re.split(r'\s*[-–—至]\s*', part)
            start, end = int(ends[0]), int(ends[-1])
            if not 1 <= start <= end <= 10000:
                errors.append('invalid_reference_range')
                continue
            indices.update(range(start, end + 1))
    return indices, errors
