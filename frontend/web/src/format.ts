import type { NextRelease, Platform } from "./types";

export const PLATFORM_NAMES: Record<Platform, string> = {
  yanmaga: "YanMaga",
  comicdays: "Comic DAYS",
  comicwalker: "ComicWalker",
  nicovideo: "NicoNico Manga",
  pocket: "Magazine Pocket",
  webry: "Sunday Webry",
  kuragebunch: "Kurage Bunch",
  championcross: "Champion Cross",
  "6b": "6B Manga",
  jumpplus: "Shonen Jump+",
  tonarinoyj: "Tonari no Young Jump",
  other: "Другое",
};

export const PLATFORM_OPTIONS: Array<{ value: Platform; label: string }> = [
  { value: "yanmaga", label: "YanMaga" },
  { value: "comicdays", label: "Comic DAYS" },
  { value: "comicwalker", label: "ComicWalker" },
  { value: "nicovideo", label: "NicoNico Manga" },
  { value: "pocket", label: "Magazine Pocket" },
  { value: "webry", label: "Sunday Webry" },
  { value: "kuragebunch", label: "Kurage Bunch" },
  { value: "championcross", label: "Champion Cross" },
  { value: "6b", label: "6B Manga" },
  { value: "jumpplus", label: "Shonen Jump+" },
  { value: "tonarinoyj", label: "Tonari no Young Jump" },
  { value: "other", label: "Другое (без мониторинга)" },
];

export const SERIES_STATUS_NAMES: Record<string, string> = {
  ongoing: "Выходит",
  completed: "Завершён",
  hiatus: "Приостановлен",
};

export function detectPlatformCode(url: string): Platform | null {
  try {
    const host = new URL(url).hostname.toLowerCase();
    if (host.endsWith("yanmaga.jp")) return "yanmaga";
    if (host.endsWith("comic-days.com")) return "comicdays";
    if (host.endsWith("comic-walker.com")) return "comicwalker";
    if (host.endsWith("manga.nicovideo.jp")) return "nicovideo";
    if (host.endsWith("pocket.shonenmagazine.com")) return "pocket";
    if (host.endsWith("sunday-webry.com")) return "webry";
    if (host.endsWith("kuragebunch.com")) return "kuragebunch";
    if (host.endsWith("championcross.jp")) return "championcross";
    if (host === "6b-manga.com" || host.endsWith(".6b-manga.com")) return "6b";
    if (host === "shonenjumpplus.com" || host.endsWith(".shonenjumpplus.com")) return "jumpplus";
    if (host === "tonarinoyj.jp" || host.endsWith(".tonarinoyj.jp")) return "tonarinoyj";
    return null;
  } catch {
    return null;
  }
}

export function detectPlatformHint(url: string): string | null {
  const code = detectPlatformCode(url);
  return code ? PLATFORM_NAMES[code] : null;
}

/**
 * Название читалки для единой ссылки семейства Lib.
 * Домены могут меняться (например, shlib.life), поэтому смотрим на узнаваемые части хоста
 * и не требуем жёсткого совпадения.
 */
export function libSiteLabel(url: string): string {
  try {
    const host = new URL(url).hostname.toLowerCase();
    if (host.includes("mangalib")) return "MangaLib";
    if (host.includes("hentailib")) return "HentaiLib";
    if (host.includes("shlib") || host.includes("slashlib") || host.includes("slib")) return "SlashLib";
  } catch {
    // некорректный адрес — покажем общую подпись
  }
  return "Читалка";
}

function parseDateOnly(value: string): Date {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(year, (month || 1) - 1, day || 1);
}

export function fmtDate(value?: string | null): string {
  if (!value) return "—";
  const date = parseDateOnly(value.slice(0, 10));
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", year: "numeric" }).format(date);
}

export function fmtDateShort(value?: string | null): string {
  if (!value) return "—";
  const date = parseDateOnly(value.slice(0, 10));
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short" }).format(date);
}

export function fmtDateTime(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function todayISO(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function relativeTime(value?: string | null): string {
  if (!value) return "ещё не проверялся";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const diffMs = date.getTime() - Date.now();
  const abs = Math.abs(diffMs);
  const rtf = new Intl.RelativeTimeFormat("ru-RU", { numeric: "auto" });
  if (abs < 60_000) return "только что";
  if (abs < 3_600_000) return rtf.format(Math.round(diffMs / 60_000), "minute");
  if (abs < 86_400_000) return rtf.format(Math.round(diffMs / 3_600_000), "hour");
  if (abs < 7 * 86_400_000) return rtf.format(Math.round(diffMs / 86_400_000), "day");
  return fmtDateTime(value);
}

export function plural(n: number, forms: [string, string, string]): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  if (abs > 10 && abs < 20) return forms[2];
  if (last > 1 && last < 5) return forms[1];
  if (last === 1) return forms[0];
  return forms[2];
}

export function daysUntil(value: string): { days: number; label: string } {
  const target = parseDateOnly(value);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((target.getTime() - today.getTime()) / 86_400_000);
  let label: string;
  if (days === 0) label = "сегодня";
  else if (days === 1) label = "завтра";
  else if (days === -1) label = "вчера";
  else if (days > 0) label = `через ${days} ${plural(days, ["день", "дня", "дней"])}`;
  else label = `${Math.abs(days)} ${plural(Math.abs(days), ["день", "дня", "дней"])} назад`;
  return { days, label };
}

export function nextReleaseSourceLabel(source: NextRelease["source"]): string {
  if (source === "manual") return "указано вручную";
  if (source === "announced") return "анонс сайта";
  return "оценка по выходам";
}

export function formatBytes(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return "0 Б";
  const units = ["Б", "КБ", "МБ", "ГБ", "ТБ"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = unit === 0 ? 0 : value >= 100 ? 0 : 1;
  return `${value.toLocaleString("ru-RU", { maximumFractionDigits: digits })} ${units[unit]}`;
}

export function formatChapterNumber(value: number | null): string {
  if (value === null || value === undefined) return "Спец.";
  return Number.isInteger(value) ? String(value) : String(value).replace(".", ",");
}

export function chapterNumberBadge(value: number | null): string {
  return value === null ? "Спец." : `№ ${formatChapterNumber(value)}`;
}

export const JOB_TYPE_NAMES: Record<string, string> = {
  check_series: "Проверка источника",
  download_chapter: "Скачивание raw",
};

export const JOB_STATUS_NAMES: Record<string, string> = {
  queued: "В очереди",
  running: "Выполняется",
  cancelling: "Отмена…",
  cancelled: "Отменено",
  succeeded: "Готово",
  failed: "Ошибка",
};

export const ACCESS_NAMES: Record<string, string> = {
  free: "Бесплатно",
  locked: "Платно / по билету",
  expired: "Срок чтения истёк",
  unknown: "Доступ не определён",
};

export function truncate(text: string, max = 140): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

export function shortUrl(url: string): string {
  try {
    const parsed = new URL(url);
    return parsed.hostname.replace(/^www\./, "") + (parsed.pathname.length > 1 ? parsed.pathname : "");
  } catch {
    return url;
  }
}
