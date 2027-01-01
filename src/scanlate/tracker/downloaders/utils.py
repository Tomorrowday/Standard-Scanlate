from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image

from scanlate.core.image_modes import normalize_page_png


def detect_image_extension(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "avif"
    return None


def xor_bytes(data: bytes, key: bytes) -> bytes:
    if not key:
        return data
    key_len = len(key)
    return bytes(byte ^ key[index % key_len] for index, byte in enumerate(data))


def save_page(target_dir: Path, number: int, data: bytes) -> Path:
    extension = detect_image_extension(data)
    if extension is None:
        raise ValueError("Полученные данные не являются изображением")
    path = target_dir / f"{number:03d}.{extension}"
    path.write_bytes(data)
    return path


def _encode_image(image: Image.Image, original_format: str) -> bytes:
    output = BytesIO()
    if original_format == "JPEG":
        image.save(output, format="JPEG", quality=95, subsampling=0)
    elif original_format == "WEBP":
        image.save(output, format="WEBP", quality=95)
    elif original_format == "PNG":
        image.save(output, format="PNG")
    else:
        image.save(output, format=original_format)
    return output.getvalue()


def unscramble_baku_image(data: bytes) -> bytes:
    """Раскладывает страницу GigaViewer (choJuGiga="baku") обратно.

    Сервер отдаёт картинку, в которой 16 плиток 4×4 переставлены
    транспонированием (та же логика, что в DRM-скрипте ридера).
    """
    image = Image.open(BytesIO(data))
    image.load()
    original_format = (image.format or "JPEG").upper()
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")

    width, height = image.size
    divide = 4
    multiple = 8
    cell_width = (width // (divide * multiple)) * multiple
    cell_height = (height // (divide * multiple)) * multiple
    if cell_width <= 0 or cell_height <= 0:
        return data

    solved = image.copy()
    for index in range(divide * divide):
        source_y = (index // divide) * cell_height
        source_x = (index % divide) * cell_width
        destination_index = (index % divide) * divide + (index // divide)
        destination_x = (destination_index % divide) * cell_width
        destination_y = (destination_index // divide) * cell_height
        tile = image.crop((source_x, source_y, source_x + cell_width, source_y + cell_height))
        solved.paste(tile, (destination_x, destination_y))

    return _encode_image(solved, original_format)


POCKET_SCRAMBLE_ALPHABETS = ("svdk0m7acl", "q6jtf2xnog")


def pocket_scramble_order(
    scramble_seed: str, title_id: int, episode_id: int, divide: int = 4
) -> list[int] | None:
    """Возвращает порядок плиток 4×4 для нового шифрования Magazine Pocket.

    Ридер сайта передаёт seed в поле ``scramble_seed`` и расшифровывает его
    через WASM: символы seed переводятся в цифры алфавитом, зависящим от
    чётности title_id, затем число XOR-ится с title_id + episode_id и
    используется как начальное состояние xorshift32 для сортировки плиток.
    """
    alphabet = POCKET_SCRAMBLE_ALPHABETS[title_id & 1]
    digits: list[str] = []
    for char in scramble_seed:
        index = alphabet.find(char)
        if index < 0:
            return None
        digits.append(str(index))
    if not digits:
        return None
    try:
        seed_value = int("".join(digits))
    except ValueError:
        return None
    if seed_value > 0xFFFFFFFF:
        return None

    state = (seed_value ^ ((title_id + episode_id) & 0xFFFFFFFF)) & 0xFFFFFFFF
    tiles: list[tuple[int, int]] = []
    for index in range(divide * divide):
        state ^= (state << 13) & 0xFFFFFFFF
        state ^= state >> 17
        state ^= (state << 5) & 0xFFFFFFFF
        state &= 0xFFFFFFFF
        tiles.append((state, index))
    tiles.sort(key=lambda item: item[0])
    return [index for _key, index in tiles]


def unscramble_pocket_image(
    data: bytes,
    scramble_seed: str,
    title_id: int,
    episode_id: int,
    divide: int = 4,
) -> bytes:
    """Раскладывает страницу Magazine Pocket по её ``scramble_seed``."""
    order = pocket_scramble_order(scramble_seed, title_id, episode_id, divide)
    if order is None:
        return data
    image = Image.open(BytesIO(data))
    image.load()
    original_format = (image.format or "JPEG").upper()
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")

    width, height = image.size
    multiple = 8
    cell_width = (width // (divide * multiple)) * multiple
    cell_height = (height // (divide * multiple)) * multiple
    if cell_width <= 0 or cell_height <= 0:
        return data

    solved = image.copy()
    for destination_index, source_index in enumerate(order):
        source_x = (source_index % divide) * cell_width
        source_y = (source_index // divide) * cell_height
        destination_x = (destination_index % divide) * cell_width
        destination_y = (destination_index // divide) * cell_height
        tile = image.crop((source_x, source_y, source_x + cell_width, source_y + cell_height))
        solved.paste(tile, (destination_x, destination_y))

    return _encode_image(solved, original_format)
