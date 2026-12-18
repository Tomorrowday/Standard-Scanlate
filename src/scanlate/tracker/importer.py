from __future__ import annotations

import re
from dataclasses import dataclass

from .parsing import clean_space, detect_platform, normalize_source_url

URL_RE = re.compile(r"https?://\S+")
DATE_HINT_RE = re.compile(r"^\d{1,2}\.\d{1,2}(?:\.\d{2,4})?$")
STOP_SECTION_RE = re.compile(r"^(интересное|интересности|потом|заметки)\b", re.I)


@dataclass
class ImportCandidate:
    title_original: str
    source_url: str
    platform: str
    notes: str | None = None
    date_hint: str | None = None


def parse_ongoing_text(text: str) -> list[ImportCandidate]:
    """Разбирает активный список «Онгоинги.txt» до раздела «Интересное»."""
    result: list[ImportCandidate] = []
    seen: set[str] = set()

    for line in text.splitlines():
        stripped = line.strip()
        if STOP_SECTION_RE.match(stripped):
            break
        match = URL_RE.search(line)
        if not match:
            continue

        url = match.group(0).rstrip(").,;")
        prefix = line[: match.start()]
        parts = [part.strip() for part in re.split(r"\t+", prefix) if part.strip()]

        date_hint: str | None = None
        if len(parts) > 1 and DATE_HINT_RE.fullmatch(parts[-1]):
            date_hint = parts.pop()

        title = clean_space(" ".join(parts)) or url
        platform = detect_platform(url)
        source_url = normalize_source_url(url, platform)
        if source_url in seen:
            continue
        seen.add(source_url)
        notes = f"Дата из исходного файла: {date_hint}" if date_hint else None
        result.append(
            ImportCandidate(
                title_original=title,
                source_url=source_url,
                platform=platform,
                notes=notes,
                date_hint=date_hint,
            )
        )

    return result
