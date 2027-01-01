export type Platform =
  | "yanmaga"
  | "comicdays"
  | "comicwalker"
  | "nicovideo"
  | "pocket"
  | "webry"
  | "kuragebunch"
  | "championcross"
  | "6b"
  | "jumpplus"
  | "tonarinoyj"
  | "other";
export type SeriesStatus = "ongoing" | "completed" | "hiatus";

export interface NextRelease {
  date: string;
  source: "manual" | "announced" | "forecast";
  range_start?: string | null;
  range_end?: string | null;
  confidence?: string;
  note?: string | null;
  interval_days?: number;
  intervals_used?: number;
}

export interface CheckRun {
  id: number;
  series_id: number;
  checked_at: string;
  ok: boolean;
  new_chapters: number;
  message: string | null;
  duration_ms: number | null;
}

export interface Job {
  id: number;
  type: "check_series" | "download_chapter" | string;
  status: "queued" | "running" | "cancelling" | "cancelled" | "succeeded" | "failed" | string;
  series_id: number | null;
  chapter_id: number | null;
  progress: number;
  message: string | null;
  error: string | null;
  attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  series_title: string | null;
  platform: Platform | null;
  chapter_label: string | null;
}

export interface Chapter {
  id: number;
  uid?: string | null;
  series_id: number;
  external_id: string | null;
  number: number | null;
  label: string;
  title: string | null;
  kind: "regular" | "special" | string;
  official_url: string | null;
  fallback_url: string | null;
  released: boolean;
  released_at: string | null;
  first_seen_at: string;
  downloaded: boolean;
  downloaded_at: string | null;
  translated: boolean;
  translated_at: string | null;
  published: boolean;
  published_at: string | null;
  published_note: string | null;
  access_status: "free" | "locked" | "expired" | "unknown" | string;
  raw_status: "none" | "queued" | "downloading" | "ready" | "failed" | string;
  raw_path: string | null;
  raw_pages: number | null;
  raw_downloaded_at: string | null;
  raw_source: "downloader" | "manual" | null;
  raw_error: string | null;
  upscale_error?: string | null;
  upscale_job?: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
  translator_title_id?: number | null;
  translator_chapter_id?: number | null;
  clean_project_id?: string | null;
}

export interface ChapterTask extends Chapter {
  series_title: string;
  title_original: string;
  platform: Platform;
  platform_name: string;
}

export interface SeriesSummary {
  id: number;
  title_original: string;
  title_ru: string | null;
  platform: Platform;
  platform_name: string;
  source_url: string;
  alternate_source_url: string | null;
  alternate_platform: Platform | null;
  alternate_platform_name: string | null;
  cover_url: string | null;
  status: SeriesStatus;
  is_tracked: boolean;
  auto_download_new: boolean;
  archived: boolean;
  sort_order: number;
  lib_url: string | null;
  shikimori_url: string | null;
  next_release: NextRelease | null;
  next_release_date: string | null;
  update_schedule: string | null;
  last_checked_at: string | null;
  last_check_status: "ok" | "error" | null;
  last_check_error: string | null;
  chapters_total: number;
  chapters_released: number;
  chapters_downloaded: number;
  chapters_translated: number;
  chapters_published: number;
  chapters_awaiting_translation: number;
  chapters_awaiting_publish: number;
  latest_chapter: Chapter | null;
  latest_release_at?: string | null;
  last_activity_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SeriesDetail extends SeriesSummary {
  description: string | null;
  notes: string | null;
  next_release_announced_date: string | null;
  next_release_announcement: string | null;
  next_release_announced_at: string | null;
  update_schedule: string | null;
  check_interval_minutes: number | null;
  chapters: Chapter[];
  checks: CheckRun[];
  translator_title_id?: number | null;
}

export interface DashboardData {
  stats: {
    series: number;
    released: number;
    downloaded: number;
    translated: number;
    published: number;
    awaiting_translation: number;
    awaiting_publish: number;
    tracked: number;
    active_jobs: number;
    problems: number;
  };
  awaiting_translation: ChapterTask[];
  awaiting_publish: ChapterTask[];
  recent_releases: ChapterTask[];
  upcoming: Array<{ series: SeriesSummary; next_release: NextRelease }>;
  problems: SeriesSummary[];
  active_jobs: Job[];
  failed_jobs: Job[];
}

export interface Settings {
  library_root: string;
  raw_dir: string;
  browser_profile_dir: string;
  check_interval_minutes: number;
  scan_mode: "on_start" | "daily" | "weekly" | "interval" | string;
  release_poll_interval_minutes: number;
  browser_headless: boolean;
  delete_to_trash: boolean;
}

export interface ImportCandidate {
  title_original: string;
  source_url: string;
  platform: Platform;
  platform_name: string;
  notes: string | null;
  date_hint: string | null;
  exists: boolean;
  existing_id: number | null;
}

export interface ImportPreview {
  filename?: string;
  candidates: ImportCandidate[];
}

export interface ImportResult {
  created: SeriesSummary[];
  skipped: Array<{ source_url: string; id: number; title: string }>;
  jobs: Job[];
}

export interface SeriesPayload {
  title_original: string;
  title_ru?: string | null;
  source_url: string;
  alternate_source_url?: string | null;
  platform?: Platform | null;
  alternate_platform?: Platform | null;
  cover_url?: string | null;
  lib_url?: string | null;
  shikimori_url?: string | null;
  description?: string | null;
  notes?: string | null;
  status?: SeriesStatus;
  is_tracked?: boolean;
  auto_download_new?: boolean;
  archived?: boolean;
  next_release_date?: string | null;
  check_interval_minutes?: number | null;
}

export interface SeriesDraft {
  title_original: string;
  title_ru?: string | null;
  source_url: string;
  alternate_source_url?: string | null;
  platform?: Platform | "";
  cover_url?: string | null;
  lib_url?: string | null;
  shikimori_url?: string | null;
  description?: string | null;
  notes?: string | null;
  status?: SeriesStatus;
  is_tracked?: boolean;
  auto_download_new?: boolean;
  next_release_date?: string | null;
  check_interval_minutes?: number | null;
}

export interface DiscoveryFeedOption {
  id: string;
  name: string;
}

export interface DiscoveryKindOption {
  value: string;
  label: string;
}

export interface DiscoveryDayOption {
  id: string;
  name: string;
}

export interface DiscoverySource {
  id: string;
  name: string;
  description: string;
  site_url: string;
  feeds: DiscoveryFeedOption[];
  kinds: DiscoveryKindOption[];
  days?: DiscoveryDayOption[];
}

export interface DiscoveryMeta {
  sources: DiscoverySource[];
}

export interface DiscoveryGenre {
  id: string;
  name: string;
  name_en?: string;
  group?: string;
}

export interface DiscoveryItem {
  id: string;
  source: string;
  source_name: string;
  external_id: string;
  title: string;
  title_original: string;
  title_ru: string | null;
  title_native: string | null;
  url: string;
  cover_url: string | null;
  description: string | null;
  genres: string[];
  genre_ids: string[];
  kind: string;
  kind_name: string;
  status: string;
  status_name: string;
  score: number | null;
  year: number | null;
  aired_on: string | null;
  released_on: string | null;
  added_at: string | null;
  updated_at: string | null;
  chapters: number | null;
  volumes: number | null;
  publisher: string | null;
  author: string | null;
  original_language: string | null;
  next_update: string | null;
  next_update_date: string | null;
  rank: number | null;
  day?: string | null;
}

export interface DiscoveryFeedResponse {
  source: string;
  source_name: string;
  feed: string;
  feed_name: string;
  items: DiscoveryItem[];
  page: number;
  limit: number;
  total: number | null;
  has_more: boolean;
  fetched_at: string;
  cached: boolean;
}

export interface ChapterPayload {
  number?: number | null;
  title?: string | null;
  label?: string | null;
  released?: boolean;
  downloaded?: boolean;
  translated?: boolean;
  published?: boolean;
  published_note?: string | null;
}

export interface LibraryStageInfo {
  stage: string;
  path: string | null;
  exists: boolean;
  present: boolean;
  files: number;
  bytes: number;
  state?: string | null;
  status?: string;
  upstream_missing?: boolean;
}

export interface LibraryStageState {
  stage: string;
  state: string;
  updated_at: string | null;
  source_fingerprint: string | null;
  details: Record<string, unknown> | null;
}

export interface LibraryCacheStats {
  path: string;
  exists: boolean;
  files: number;
  bytes: number;
}

export interface LibraryChapterInfo {
  chapter_id: number;
  uid: string | null;
  series_id: number;
  series_uid: string | null;
  series_title?: string;
  number: number | null;
  label: string;
  title: string | null;
  kind: string;
  folder_path: string | null;
  prospective_folder_path: string | null;
  folder_exists: boolean;
  layout?: "canonical" | "legacy" | "mixed" | "empty" | string;
  statuses?: {
    source_received: boolean;
    cleaned: boolean;
    upscaled: boolean;
    in_translation: boolean;
    translated: boolean;
  };
  stages: Record<string, LibraryStageInfo>;
  translation_parts: Record<string, LibraryStageInfo>;
  stage_states: Record<string, LibraryStageState>;
  stale_stages: string[];
  upstream_missing_stages: string[];
  total_files: number;
  total_bytes: number;
  cache: { pid?: string | null; exists?: boolean; files: number; bytes: number };
  raw_status: string;
  raw_path: string | null;
  raw_pages: number | null;
  downloaded: boolean;
  translated: boolean;
  published: boolean;
  clean_project_id?: string | null;
  translator_title_id?: number | null;
  translator_chapter_id?: number | null;
}

export interface LibraryVolumeInfo {
  volume_id: number;
  uid: string | null;
  series_id: number;
  series_uid: string | null;
  series_title: string;
  number: number | null;
  label: string;
  folder_path: string | null;
  folder_exists: boolean;
  stages: Record<string, LibraryStageInfo & { pages?: number }>;
  operations?: { retouch: boolean; upscale: boolean };
  pages_count: number;
  source_stage: string | null;
  chapter_markers: Array<{
    number: string;
    label?: string;
    title?: string;
    start_page: number;
    target_chapter_id?: number | null;
  }>;
  split_completed_at: string | null;
  clean_project_id: string | null;
  total_bytes: number;
  total_files: number;
  pages?: VolumePageInfo[];
  split_chapters?: Array<{ chapter_id: number; number: number | null; label: string; pages: number }>;
}

export interface VolumePageInfo {
  index: number;
  filename: string;
  stage: string;
  size: number;
  mtime_ns: number;
  url: string;
  thumb_url: string;
}

export interface LibrarySeriesInfo {
  series_id: number;
  uid: string | null;
  title_original: string;
  title_ru: string | null;
  name: string;
  platform: Platform;
  folder_path: string | null;
  prospective_folder_path: string;
  folder_exists: boolean;
  total_bytes: number;
  total_files: number;
  cache_bytes: number;
  cache_files: number;
  chapters: LibraryChapterInfo[];
  volumes?: LibraryVolumeInfo[];
}

export interface LibraryDiskUsage {
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
}

export interface LibraryTrashItem {
  name: string;
  path: string;
  files: number;
  bytes: number;
  moved_at: string | null;
}

export interface LibraryTrashOverview {
  path: string;
  exists: boolean;
  files: number;
  bytes: number;
  entries: number;
  items: LibraryTrashItem[];
}

export interface LibraryCacheOverview {
  thumbnails: LibraryCacheStats;
  tmp: LibraryCacheStats;
  trash?: LibraryTrashOverview;
  total_files: number;
  total_bytes: number;
}

export interface LibraryTree {
  library_root: string;
  series_count: number;
  chapters_count: number;
  total_files: number;
  total_bytes: number;
  disk: LibraryDiskUsage | null;
  cache: LibraryCacheOverview;
  series: LibrarySeriesInfo[];
}

export interface LibraryStageDeletePreview {
  chapter_id: number;
  stage: string;
  label: string;
  path: string | null;
  removed: boolean;
  present: boolean;
  files: number;
  bytes: number;
  freed_bytes: number;
  to_trash?: boolean;
  legacy_protected?: boolean;
  requires_legacy_confirmation?: boolean;
  trashed_path?: string | null;
  warnings: string[];
}

export interface LibrarySeriesStageDeleteItem {
  chapter_id: number;
  label: string;
  path: string;
  files: number;
  bytes: number;
  removed: boolean;
  trashed_path?: string | null;
}

export interface LibrarySeriesStageDeletePreview {
  series_id: number;
  series_title: string;
  stage: string;
  label: string;
  chapters_total: number;
  chapters_affected: number;
  items: LibrarySeriesStageDeleteItem[];
  removed: boolean;
  present: boolean;
  files: number;
  bytes: number;
  freed_bytes: number;
  to_trash?: boolean;
  trashed_path?: string | null;
  warnings: string[];
}

export interface LibraryGarbageItem {
  type: string;
  path: string;
  reason: string;
  size_bytes: number;
  files: number;
}

export interface LibraryGarbageReport {
  library_root: string;
  items: LibraryGarbageItem[];
  total_items: number;
  total_bytes: number;
  delete_to_trash?: boolean;
}

export interface LibraryCacheCleanPreview {
  target: string;
  scope: string;
  chapter_id: number | null;
  path: string | null;
  applied: boolean;
  removed: boolean;
  files: number;
  bytes: number;
  freed_bytes: number;
  message: string;
}

export interface UpscaleDevice {
  id?: string;
  name?: string;
  vram?: number;
  compute_capability?: string;
  [key: string]: unknown;
}

export interface UpscaleProfile {
  name: string;
  label: string;
  preset: string;
  format: string;
  scale: number;
  filename: string;
  overwrite: boolean;
  progress: string;
  control: string;
  flags: string[];
}

export interface UpscaleSystemInfo {
  available: boolean;
  exe: string | null;
  path: string | null;
  version: string | null;
  version_ok: boolean;
  devices: UpscaleDevice[];
  devices_ok: boolean;
  device: string | null;
  model_dirs: string[];
  profile: UpscaleProfile;
  profile_args: string[];
  error: string | null;
  warning: string | null;
  active_job?: UpscaleJob | null;
}

export interface UpscaleJob {
  id: string;
  target_type?: "chapter" | "volume" | string;
  target_id?: number;
  volume_id?: number | null;
  chapter_id: number;
  chapter_uid: string;
  chapter_label: string;
  series_id: number;
  series_title: string;
  library_root: string;
  chapter_dir: string;
  input_stage: string;
  input_dir: string;
  input_files: string[];
  total: number;
  completed: number;
  failed: number;
  failures: Array<Record<string, unknown>>;
  progress: number;
  progress_percent: number;
  current_file: string | null;
  status: "queued" | "running" | "cancelling" | "done" | "error" | "cancelled" | string;
  output_dir: string;
  tmp_dir: string;
  log_file: string;
  profile: UpscaleProfile;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
  elapsed_sec: number;
  eta_sec: number | null;
  error: string | null;
  cancel_requested: boolean;
  active: boolean;
}

export interface UpscaleVolumeInfo {
  volume_id: number;
  volume_uid: string | null;
  series_id: number;
  series_uid: string | null;
  series_title: string;
  label: string;
  number: number | null;
  folder_path: string | null;
  raw_pages: number;
  retouch_pages: number;
  retouch_complete: boolean;
  retouch_applied?: boolean;
  upscale_applied?: boolean;
  input_stage: "raw" | "retouch" | "translation" | null;
  input_pages: number;
  input_dir: string | null;
  input_resolution?: number[] | null;
  upscale_resolution?: number[] | null;
  needs_upscale?: boolean;
  can_upscale: boolean;
  upscale: {
    path: string | null;
    exists: boolean;
    present: boolean;
    files: number;
    bytes: number;
  };
}

export interface UpscaleVolumesResponse {
  library_root: string;
  volumes: UpscaleVolumeInfo[];
}

export interface GlossaryItem {
  id: number;
  title_id: number;
  jap_word: string;
  rus_word: string;
  context: string;
}

export interface CharacterItem {
  id: number;
  title_id: number;
  name: string;
  original_name: string;
  description: string;
  role: string;
}

export interface UpscaleChapterInfo {
  chapter_id: number;
  chapter_uid: string | null;
  series_id: number;
  series_uid: string | null;
  series_title: string;
  title_original: string | null;
  label: string;
  number: number | null;
  kind: string | null;
  folder_path: string | null;
  raw_pages: number;
  retouch_pages: number;
  retouch_complete: boolean;
  retouch_applied?: boolean;
  upscale_applied?: boolean;
  input_stage: "raw" | "retouch" | "translation" | null;
  input_pages: number;
  input_dir: string | null;
  input_resolution?: number[] | null;
  upscale_resolution?: number[] | null;
  needs_upscale?: boolean;
  can_upscale: boolean;
  upscale: {
    path: string | null;
    exists: boolean;
    present: boolean;
    files: number;
    bytes: number;
    status: string | null;
    state: string | null;
  };
  stage_state: LibraryStageState | null;
  stale: boolean;
}

export interface UpscaleChaptersResponse {
  library_root: string;
  chapters: UpscaleChapterInfo[];
}

export interface UpscaleDeleteResponse {
  dry_run: boolean;
  requires_confirmation?: boolean;
  preview?: LibraryStageDeletePreview;
  result?: {
    files: number;
    bytes: number;
    freed_bytes: number;
    removed: boolean;
  };
}

export type ReviewChapterStatus = "new" | "in_progress" | "done";
export type ReviewPageStatus = "ok" | "issue";

export interface ReviewPageEntry {
  status: ReviewPageStatus | "";
  comment: string;
  updated_at: string | null;
}

export interface ReviewSummary {
  status: ReviewChapterStatus | string;
  last_page: number | null;
  updated_at: string | null;
  pages_total: number;
  reviewed_pages: number;
  ok_pages: number;
  issue_pages: number;
  entries?: Record<string, ReviewPageEntry>;
}

export interface ReviewChapterSummary {
  chapter_id: number;
  series_id: number;
  series_title: string;
  series_title_original?: string | null;
  label: string;
  number: number | null;
  title: string | null;
  uid: string | null;
  folder_path: string;
  translated: boolean;
  published: boolean;
  pages_count: number;
  cover_url: string;
  review: ReviewSummary;
}

export interface ReviewChaptersResponse {
  library_root: string;
  chapters: ReviewChapterSummary[];
}

export interface ReviewPageInfo {
  index: number;
  filename: string;
  width: number;
  height: number;
  size: number;
  mtime_ns: number;
  url: string;
  thumb_url: string;
}

export interface ReviewChapterDetail {
  chapter: {
    chapter_id: number;
    series_id: number;
    series_title: string;
    series_title_original?: string | null;
    label: string;
    number: number | null;
    title: string | null;
    uid: string | null;
    folder_path: string;
    translated: boolean;
    published: boolean;
    pages_count: number;
  };
  pages: ReviewPageInfo[];
  review: ReviewSummary;
}

export interface ReviewUpdateResponse {
  review: ReviewSummary;
}
