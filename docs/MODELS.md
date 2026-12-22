# Модели Standard Scanlate

Веса моделей **не входят** в git и в release-архив: они скачиваются отдельно
из HuggingFace. В интерфейсе откройте **Настройки → Модели** — там видно статус
каждой модели, точный путь, кнопка **«Скачать обязательные»** (загружает все
недостающие обязательные модели, ~0.8 ГБ), кнопки «Скачать» (где доступно),
«Открыть папку» и команда для ручной загрузки.

Если интернет к HuggingFace недоступен, скачайте модели вручную (см. раздел
ниже) и положите файлы в папку `models/`.

При использовании встроенного японского NLP (GiNZA) модель
`megagonlabs/transformers-ud-japanese-bert-large-ginza` подгружается в кэш
HuggingFace автоматически при первом обращении; в каталоге моделей её нет.

Папка моделей по умолчанию: `<проект>/models`. Другой диск можно указать
переменной `MANGA_MODELS_DIR` в `.env`. Кэш HuggingFace/PyTorch тоже лежит
внутри `models/cache/`.

## Обязательные модели

| Модель | Куда положить | Размер | Источник |
|---|---|---|---|
| Детектор баблов (YOLO) | `models/detect-bubble/<последняя версия>.pt` | ~113 МБ | https://huggingface.co/TomorrowDay/Detect-bubble-on-manga |
| LaMa — клин баблов | `models/clean-lama/anime-manga-big-lama.pt` | ~206 МБ | https://huggingface.co/TomorrowDay/anime-manga-big-lama |
| Hayai OCR v2.7 Supernova (базовая, рекомендуется) | `models/ocr/hayai-ocr-v2.7-supernova/` | ~650 МБ | https://huggingface.co/JustANormalTinkerer/hayai-ocr-v2.7-supernova |

> `anime-manga-big-lama` — перезалив сообщества: оригинальный источник не
> установлен. Проверьте условия использования перед публикацией/использованием.

## Опциональные модели

| Модель | Куда положить | Размер | Источник |
|---|---|---|---|
| U-Net маски текста (brush) | `models/brush/<последняя версия>.pt` | ~98 МБ | https://huggingface.co/TomorrowDay/standard-scanlate-brush-unet |
| Manga OCR Base (запасная) | `models/cache/huggingface/` (скачивается автоматически) | ~450 МБ | https://huggingface.co/kha-white/manga-ocr-base |
| Manga OCR Base CPT | `models/ocr/manga-ocr-base-CPT/` | ~450 МБ | https://huggingface.co/muscgab/manga-ocr-base-CPT |
| PaddleOCR-VL For Manga | `models/ocr/PaddleOCR-VL-For-Manga/` | ~1.9 ГБ | https://huggingface.co/jzhang533/PaddleOCR-VL-For-Manga |

Без brush-модели клин работает через эвристику OpenCV (`brush_model=opencv`).
По практике все перечисленные модели вместе занимают не больше ~3,5 ГБ
видеопамяти (комфортно хватает GPU с 4 ГБ VRAM). Дополнительные OCR-модели
содержат собственный Python-код (`trust_remote_code`), который выполняется
локально при загрузке модели.

## Скачать автоматически

### Из интерфейса

**Настройки → Модели → Скачать**. Если репозиторий публичный и доступен через
`huggingface_hub`, файл/папка скачается в правильное место, а статус обновится.

### Из командной строки

```powershell
# Список и статус моделей
uv run python -m scanlate.models_cli list
uv run python -m scanlate.models_cli status

# Скачать конкретную модель из каталога
uv run python -m scanlate.models_cli download detect-bubble-v3.3
uv run python -m scanlate.models_cli download anime-manga-big-lama
```

## Скачать вручную

Если модель не скачивается через библиотеку (например, нужен ручной выбор
файлов или не устраивает автоматический кэш), скачайте её с сайта HuggingFace
или через CLI `hf`:

```powershell
# Один файл
hf download TomorrowDay/Detect-bubble-on-manga v3.3.pt --local-dir models/detect-bubble
hf download TomorrowDay/anime-manga-big-lama anime-manga-big-lama.pt --local-dir models/clean-lama
hf download TomorrowDay/standard-scanlate-brush-unet 0.4-896.pt --local-dir models/brush

# Папка OCR-модели целиком
hf download muscgab/manga-ocr-base-CPT --local-dir models/ocr/manga-ocr-base-CPT
```

При скачивании с сайта HuggingFace кнопкой **Files and versions → Download**
положите файлы в папки из таблицы выше. Для собственной OCR-модели создайте
папку `models/ocr/<имя>/` и положите туда `config.json`, веса
(`model.safetensors` / `pytorch_model.bin` / `model-*.safetensors`), файлы
tokenizer/processor и `*.py`, если модель требует `trust_remote_code`. После
этого нажмите **Проверить** в настройках (или перезапустите приложение) —
модель появится в списке выбора OCR.

## Апскейлер MangaJaNai (внешний)

Апскейл использует отдельный headless-бэкенд `mangajanai_upscale.exe` из
MangaJaNaiConverterGui. Он необязателен: без него остальные разделы работают.
Проще всего положить папку `MangaJaNaiConverterGui` рядом с папкой `Standard Scanlate`
(на одном уровне), чтобы exe был в `..\MangaJaNaiConverterGui\inference\mangajanai_upscale.exe`.
Также можно положить её внутрь папки проекта. Путь задаётся переменной
`MANGA_UPSCALER_EXE` в `.env`; кроме того, бэкенд ищется в `PATH`. ONNX-модели
берутся из `aji-runtime.json` рядом с exe / стандартного pack store, либо из
`MANGA_UPSCALER_MODELS_DIR` (через `;`), либо из `models/upscaler/`.
