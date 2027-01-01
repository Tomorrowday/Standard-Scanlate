from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

JST = timezone(timedelta(hours=9))

PLATFORM_NAMES = {
    "yanmaga": "YanMaga",
    "comicdays": "Comic DAYS",
    "comicwalker": "ComicWalker",
    "nicovideo": "NicoNico Manga",
    "pocket": "Magazine Pocket",
    "webry": "Sunday Webry",
    "kuragebunch": "Kurage Bunch",
    "championcross": "Champion Cross",
    "6b": "6B Manga",
    "jumpplus": "Shonen Jump+",
    "tonarinoyj": "Tonari no Young Jump",
    "other": "Другое",
}

_FULLWIDTH = str.maketrans(
    "０１２３４５６７８９．，　",
    "0123456789., ",
)

_NUMBER_PATTERNS = [
    re.compile(r"第\s*(\d+(?:[.,]\d+)?)\s*[話话章回]"),
    re.compile(r"(\d+(?:[.,]\d+)?)\s*[話话章回]"),
    re.compile(r"(?:chapter|chap\.?|ch\.?|episode|ep\.?|глава|гл\.?)\s*#?\s*(\d+(?:[.,]\d+)?)", re.I),
    re.compile(r"[【\[]\s*(\d+(?:[.,]\d+)?)\s*(?:話|话|章|回)"),
    re.compile(r"#\s*(\d+(?:[.,]\d+)?)"),
]

_CIRCLED_PART_RE = re.compile(r"[\u2460-\u2473]")  # ① … ⑳
_CIRCLED_END_RE = re.compile(r"([\u2460-\u2473])\s*$")
_PART_SUFFIX_RE = re.compile(r"(前編|中編|後編)\s*$")
_PART_NUMBERS = {"前編": 1, "中編": 2, "後編": 3}
_DASH_PART_RE = re.compile(
    r"(?:第\s*\d+(?:[.,]\d+)?\s*[話话章回]|#\s*\d+(?:[.,]\d+)?)\s*[-‐‑‒–—−ー]\s*(\d+)"
)
# Magazine Pocket иногда подписывает части как «【第55話(2)】».
_PAREN_PART_RE = re.compile(r"[話话章回]\s*\(\s*(\d+)\s*\)")


def clean_space(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.replace("\u3000", " ")).strip()


def parse_chapter_number(text: str | None) -> float | None:
    """Извлекает номер главы из японской/английской/русской подписи.

    Разбитые на части главы вида «第１２話①» / «第１２話②» получают номера
    12.01 / 12.02: так части не теряются при дедупликации и сортируются рядом.
    Суффиксы «前編» / «中編» / «後編» уточняются по списку глав в
    resolve_chapter_numbers(): если это отдельные главы «第50話 … 前編» и
    «第51話 … 後編», они остаются номерами 50 и 51.
    """
    if not text:
        return None
    original = text
    normalized = unicodedata.normalize("NFKC", text).translate(_FULLWIDTH)
    base: float | None = None
    for pattern in _NUMBER_PATTERNS:
        match = pattern.search(normalized)
        if match:
            try:
                base = float(match.group(1).replace(",", "."))
                break
            except ValueError:
                continue
    if base is None:
        pure = normalized.strip()
        if re.fullmatch(r"\d+(?:[.,]\d+)?", pure):
            base = float(pure.replace(",", "."))
    if base is None:
        return None

    # Часть главы: кружок сразу после «話» («第１２話①», «第１２話 ①»).
    # Кружок в конце названия («【第123話】ベルクローゼとモニカ②») сам по себе
    # частью главы не считается: он может относиться к названию арки. Такие
    # подписи уточняются по всему списку глав в resolve_chapter_numbers().
    circled = _CIRCLED_PART_RE.search(original)
    if circled and re.search(r"[話话章回]\s*[\u2460-\u2473]", original):
        part = ord(circled.group(0)) - 0x2460 + 1
        return round(base + part / 100.0, 2)

    # Суффикс «前編/中編/後編» сам по себе не делает главу частью: на многих
    # площадках это отдельные пронумерованные главы (50, 51, ...). Частями
    # одной главы они становятся только по контексту списка (resolve_chapter_numbers).

    # Части вида «第27話-2» / «【#2-2】»: та же схема, что и с кружками.
    dash_part = _DASH_PART_RE.search(normalized)
    if dash_part:
        try:
            part = int(dash_part.group(1))
        except ValueError:
            part = 0
        if part > 0:
            return round(base + part / 100.0, 2)

    # Magazine Pocket: «【第55話(2)】» — часть в обычных/полноширинных скобках.
    paren_part = _PAREN_PART_RE.search(normalized)
    if paren_part:
        try:
            part = int(paren_part.group(1))
        except ValueError:
            part = 0
        if part > 0:
            return round(base + part / 100.0, 2)

    return base


def resolve_chapter_numbers(labels: Sequence[str | None]) -> list[float | None]:
    """Разбирает номера глав списком, уточняя части с кружком в названии.

    Если у одной базовой главы есть несколько записей с разными кружками в
    конце подписи («第１話　レイとルシア①» и «…②»), это части одной главы
    (1.01 и 1.02). Если такая запись одна («【第123話】ベルクローゼとモニカ②»),
    кружок относится к названию арки, и глава остаётся целой (123).
    """
    numbers = [parse_chapter_number(label) for label in labels]
    groups: dict[float, list[tuple[int, int]]] = {}
    for index, label in enumerate(labels):
        number = numbers[index]
        if number is None or not label:
            continue
        if abs(number - round(number)) > 1e-6:
            continue
        match = _CIRCLED_END_RE.search(label.rstrip())
        if not match:
            continue
        part = ord(match.group(1)) - 0x2460 + 1
        groups.setdefault(round(number, 6), []).append((index, part))
    for base, entries in groups.items():
        if len({part for _, part in entries}) < 2:
            continue
        for index, part in entries:
            numbers[index] = round(base + part / 100.0, 2)

    # Суффиксы «前編» / «中編» / «後編»: дробим номер только если у одной и той
    # же базовой главы в списке есть несколько разных частей. Иначе главы
    # «第50話 … 前編» и «第51話 … 後編» остаются целыми 50 и 51.
    suffix_groups: dict[float, list[tuple[int, int]]] = {}
    for index, label in enumerate(labels):
        number = numbers[index]
        if number is None or not label:
            continue
        if abs(number - round(number)) > 1e-6:
            continue
        match = _PART_SUFFIX_RE.search(label.rstrip())
        if not match:
            continue
        suffix_groups.setdefault(round(number, 6), []).append((index, _PART_NUMBERS[match.group(1)]))
    for base, entries in suffix_groups.items():
        if len({part for _, part in entries}) < 2:
            continue
        for index, part in entries:
            numbers[index] = round(base + part / 100.0, 2)
    return numbers


def normalize_chapter_label(label: str) -> str:
    return clean_space(label)


_FINAL_CHAPTER_RE = re.compile(
    r"(最終話|最終回|最終エピソード|final\s+(?:chapter|episode))",
    re.IGNORECASE,
)


def is_final_chapter_label(label: str | None) -> bool:
    """Является ли подпись главы финальной (最終話, 最終回, final chapter и т.п.)."""
    if not label:
        return False
    normalized = unicodedata.normalize("NFKC", label)
    return bool(_FINAL_CHAPTER_RE.search(normalized))


def make_manual_label(number: float | None, title: str | None = None) -> str:
    if number is None:
        return clean_space(title) or "Спецвыпуск"
    number_text = f"{number:g}"
    if title:
        return f"Глава {number_text} — {clean_space(title)}"
    return f"Глава {number_text}"


def detect_platform(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if host.endswith("yanmaga.jp"):
        return "yanmaga"
    if host.endswith("comic-days.com"):
        return "comicdays"
    if host.endswith("comic-walker.com"):
        return "comicwalker"
    if host.endswith("manga.nicovideo.jp"):
        return "nicovideo"
    if host.endswith("pocket.shonenmagazine.com"):
        return "pocket"
    if host.endswith("sunday-webry.com"):
        return "webry"
    if host.endswith("kuragebunch.com"):
        return "kuragebunch"
    if host.endswith("championcross.jp"):
        return "championcross"
    if host == "6b-manga.com" or host.endswith(".6b-manga.com"):
        return "6b"
    if host == "shonenjumpplus.com" or host.endswith(".shonenjumpplus.com"):
        return "jumpplus"
    if host == "tonarinoyj.jp" or host.endswith(".tonarinoyj.jp"):
        return "tonarinoyj"
    return "other"


def normalize_source_url(url: str, platform: str | None = None) -> str:
    """Приводит ссылку к каноническому виду страницы тайтла."""
    raw = (url or "").strip()
    platform = platform or detect_platform(raw)
    parts = urlsplit(raw)

    if platform == "pocket":
        match = re.search(r"/title/(\d+)", parts.path)
        if match:
            return f"https://pocket.shonenmagazine.com/title/{match.group(1)}"
    if platform == "nicovideo":
        match = re.search(r"/comic/(\d+)", parts.path)
        if match:
            return f"https://sp.manga.nicovideo.jp/comic/{match.group(1)}"
    if platform in (
        "comicwalker",
        "yanmaga",
        "webry",
        "kuragebunch",
        "comicdays",
        "jumpplus",
        "tonarinoyj",
    ):
        return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") or "/", "", ""))
    if platform == "championcross":
        match = re.search(r"/series/([0-9a-zA-Z]+)", parts.path)
        if match:
            return f"https://championcross.jp/series/{match.group(1)}"
        return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") or "/", "", ""))
    if platform == "6b":
        match = re.search(r"/(?:w|read)/([0-9A-HJKMNP-TV-Za-z]{26})", parts.path)
        if match:
            kind = "read" if "/read/" in parts.path else "w"
            return f"https://6b-manga.com/{kind}/{match.group(1)}"
        return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") or "/", "", ""))
    return raw


def jst_today(now: datetime | None = None) -> date:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(JST).date()


def parse_iso_to_jst_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(JST).date()
    except ValueError:
        return None


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def parse_slash_date(value: str | None) -> date | None:
    if not value:
        return None
    match = re.search(r"(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})", value)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def infer_upcoming_month_day(text: str | None, now: datetime | None = None) -> date | None:
    """Для анонсов вида '12/28(月)' подбирает ближайший будущий год."""
    if not text:
        return None
    match = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", text)
    if not match:
        return None
    month, day = int(match.group(1)), int(match.group(2))
    today = jst_today(now)
    for year in (today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            return None
        if candidate >= today:
            return candidate
    return None
