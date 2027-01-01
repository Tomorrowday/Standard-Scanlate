from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from ..errors import LockedContentError
from ..sources.browser import goto_with_retry
from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest, ProgressCallback
from .utils import normalize_page_png

# Склейка страниц BinB из плиток и выбор видимых страниц.
# Логика портирована из Tampermonkey-скрипта пользователя (renderBinbPage/trimCanvasPadding).
RESOLVE_BINB_JS = r"""
async () => {
    const waitImage = (img) => {
        if (img.complete && img.naturalWidth > 0) return Promise.resolve();
        return new Promise((resolve) => {
            const timer = setTimeout(resolve, 3000);
            const done = () => { clearTimeout(timer); resolve(); };
            img.addEventListener('load', done, { once: true });
            img.addEventListener('error', done, { once: true });
        });
    };

    const trimCanvas = (srcCanvas) => {
        const w = srcCanvas.width, h = srcCanvas.height;
        if (w === 0 || h === 0) return srcCanvas;
        if (w / h < 0.85) return srcCanvas;
        let imgData;
        try { imgData = srcCanvas.getContext('2d').getImageData(0, 0, w, h); } catch (e) { return srcCanvas; }
        const data = imgData.data;
        const isDark = (idx) => {
            if (data[idx + 3] < 10) return true;
            return data[idx] < 22 && data[idx + 1] < 22 && data[idx + 2] < 22;
        };
        let left = 0, right = w - 1;
        scanLeft: for (let x = 0; x < w; x++) {
            for (let y = 0; y < h; y += 8) {
                if (!isDark((y * w + x) * 4)) { left = x; break scanLeft; }
            }
        }
        scanRight: for (let x = w - 1; x >= left; x--) {
            for (let y = 0; y < h; y += 8) {
                if (!isDark((y * w + x) * 4)) { right = x; break scanRight; }
            }
        }
        const trimW = right - left + 1;
        if (trimW > 200 && trimW < w * 0.99) {
            const out = document.createElement('canvas');
            out.width = trimW;
            out.height = h;
            out.getContext('2d').drawImage(srcCanvas, left, 0, trimW, h, 0, 0, trimW, h);
            return out;
        }
        return srcCanvas;
    };

    const renderPage = async (container) => {
        const imgEls = Array.from(container.querySelectorAll('img'));
        if (imgEls.length === 0) return null;
        await Promise.all(imgEls.map(waitImage));
        const valid = imgEls.filter(img => img.naturalWidth > 0 && img.naturalHeight > 0);
        if (valid.length === 0) return null;

        if (valid.length === 1) {
            const cvs = document.createElement('canvas');
            cvs.width = valid[0].naturalWidth;
            cvs.height = valid[0].naturalHeight;
            cvs.getContext('2d').drawImage(valid[0], 0, 0);
            return trimCanvas(cvs);
        }

        const cRect = container.getBoundingClientRect();
        const slices = valid.map(img => {
            const r = img.getBoundingClientRect();
            return {
                img,
                top: r.top - cRect.top,
                left: r.left - cRect.left,
                width: r.width,
                height: r.height,
                naturalWidth: img.naturalWidth,
                naturalHeight: img.naturalHeight
            };
        });
        slices.sort((a, b) => a.top - b.top);

        const scaleX = slices[0].naturalWidth / (slices[0].width || 1);
        const scaleY = slices[0].naturalHeight / (slices[0].height || 1);
        const canvas = document.createElement('canvas');
        canvas.width = Math.round(cRect.width * scaleX);
        canvas.height = Math.round(cRect.height * scaleY);
        const ctx = canvas.getContext('2d');
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';

        const isVerticalStack = slices.every(s => Math.abs(s.left - slices[0].left) < 10) &&
                                slices.every(s => Math.abs(s.naturalWidth - slices[0].naturalWidth) < 5);
        if (isVerticalStack) {
            for (const s of slices) {
                const dy = Math.round(s.top * scaleY);
                const dh = Math.round(s.height * scaleY);
                ctx.drawImage(s.img, 0, dy, canvas.width, dh);
            }
        } else {
            for (const s of slices) {
                ctx.drawImage(
                    s.img,
                    Math.round(s.left * scaleX), Math.round(s.top * scaleY),
                    Math.round(s.width * scaleX), Math.round(s.height * scaleY)
                );
            }
        }
        return trimCanvas(canvas);
    };

    let nodes = Array.from(document.querySelectorAll('[data-ptimg]'));
    if (nodes.length === 0) nodes = Array.from(document.querySelectorAll('.pt-img'));
    const vw = window.innerWidth, vh = window.innerHeight;
    const visible = nodes.filter(node => {
        const r = node.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return false;
        const visW = Math.min(r.right, vw) - Math.max(r.left, 0);
        const visH = Math.min(r.bottom, vh) - Math.max(r.top, 0);
        return visW > r.width * 0.55 && visH > r.height * 0.55;
    }).sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left);

    const result = [];
    for (const node of visible.slice(0, 2)) {
        try {
            const canvas = await renderPage(node);
            if (canvas && canvas.width > 50 && canvas.height > 50) {
                result.push({ id: node.id || '', data: canvas.toDataURL('image/png') });
            }
        } catch (e) { /* пропускаем битую страницу, попробуем на следующем шаге */ }
    }
    return result;
}
"""

PROTECTOR_CSS = """
.protector-content, .protect-message, .blocker { pointer-events: none !important; display: none !important; }
canvas, .pt-img { visibility: visible !important; opacity: 1 !important; filter: none !important; }
"""


class YanMagaDownloader(BaseDownloader):
    name = "yanmaga-browser"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        if not request.chapter_url:
            raise DownloadError("Не удалось определить ссылку на главу YanMaga")

        saved_keys: set[str] = set()
        saved_count = 0
        with request.context.browser(viewport={"width": 1280, "height": 900}) as browser:
            page = browser.pages[0] if browser.pages else browser.new_page()
            page.set_default_timeout(15_000)
            progress(2, "Открываем главу на YanMaga…")
            try:
                goto_with_retry(page, request.chapter_url)
            except Exception as exc:  # noqa: BLE001
                raise DownloadError(f"Не удалось открыть главу YanMaga: {exc}") from exc
            try:
                page.wait_for_selector("[data-ptimg] img", timeout=12_000)
            except Exception:
                pass
            page.wait_for_timeout(2200)
            try:
                page.add_style_tag(content=PROTECTOR_CSS)
            except Exception:
                pass

            unchanged_rounds = 0
            for step in range(260):
                try:
                    pages = page.evaluate(RESOLVE_BINB_JS) or []
                except Exception:
                    pages = []

                new_found = False
                for item in reversed(pages):  # справа налево — порядок чтения японской манги
                    data_url = str(item.get("data") or "")
                    page_id = str(item.get("id") or "")
                    if not data_url.startswith("data:image/") or "," not in data_url:
                        continue
                    key = page_id or hashlib.sha1(data_url.encode("utf-8")).hexdigest()
                    if key in saved_keys:
                        continue
                    try:
                        raw = base64.b64decode(data_url.split(",", 1)[1])
                    except Exception:
                        continue
                    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                        continue
                    raw = normalize_page_png(raw)
                    saved_count += 1
                    saved_keys.add(key)
                    new_found = True
                    (target_dir / f"{saved_count:03d}.png").write_bytes(raw)
                    progress(min(92.0, 4.0 + saved_count * 4.0), f"Скачано страниц: {saved_count}")

                if new_found:
                    unchanged_rounds = 0
                else:
                    unchanged_rounds += 1
                    limit = 4 if saved_count else 5
                    if unchanged_rounds >= limit:
                        break

                page.keyboard.press("ArrowLeft")
                page.wait_for_timeout(1800)

        if saved_count == 0:
            raise LockedContentError(
                "Глава YanMaga недоступна для чтения (закрыта, требует входа или покупки)"
            )
        return DownloadOutcome(pages=saved_count, adapter=self.name)
