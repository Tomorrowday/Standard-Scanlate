import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "./api";
import { ChangelogModal } from "./components/ChangelogModal";
import { Icon, type IconName } from "./components/Icon";
import type { Job } from "./types";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  end?: boolean;
  hint?: string;
  external?: boolean;
}

const MAIN_NAV: NavItem[] = [
  { to: "/", label: "Обзор", icon: "dashboard", end: true },
  { to: "/series", label: "Тайтлы", icon: "books" },
  { to: "/discover", label: "Новинки", icon: "spark", hint: "анонсы и новые тайтлы" },
  { to: "/jobs", label: "Задачи", icon: "jobs" },
];

const PIPELINE_NAV: NavItem[] = [
  { to: "/library", label: "Библиотека", icon: "folder", hint: "этапы и файлы" },
  { to: "/volumes", label: "Тома", icon: "book", hint: "импорт и разбиение на главы" },
  { to: "/clean", label: "Чистка сканов", icon: "brush", hint: "ретушь и водяные знаки" },
  { to: "/translation", label: "Перевод", icon: "translate", hint: "редактор перевода" },
  { to: "/upscale", label: "Апскейл", icon: "upscale", hint: "MangaJaNai 2×" },
  { to: "/stitch", label: "Склейка страниц", icon: "stitch", hint: "после перевода" },
  { to: "/review", label: "Просмотр", icon: "eye", hint: "вычитка готовой манги" },
];

const FOOT_NAV: NavItem[] = [{ to: "/settings", label: "Настройки", icon: "settings" }];

export function Layout() {
  const location = useLocation();
  const [activeJobs, setActiveJobs] = useState(0);
  const isEmbed =
    location.pathname === "/translation" ||
    location.pathname.startsWith("/translation/") ||
    location.pathname === "/clean" ||
    location.pathname.startsWith("/clean/");
  const isReviewReader =
    location.pathname === "/review" && new URLSearchParams(location.search).has("chapter");

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const jobs = await api.get<Job[]>("/jobs?limit=30");
        if (!cancelled) {
          setActiveJobs(jobs.filter((job) => job.status === "queued" || job.status === "running").length);
        }
      } catch {
        // Индикатор в сайдбаре не критичен для работы страницы.
      }
    };
    void load();
    const timer = window.setInterval(load, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  const renderLink = (item: NavItem) => {
    const content = (
      <>
        <Icon name={item.icon} size={19} />
        <span className="side-link-text">
          <span>{item.label}</span>
          {item.hint ? <small className="side-hint">{item.hint}</small> : null}
        </span>
        {item.to === "/jobs" && activeJobs > 0 ? <span className="nav-count">{activeJobs}</span> : null}
      </>
    );
    if (item.external) {
      const isExternalActive = location.pathname.startsWith(item.to);
      return (
        <a key={item.to} href={item.to} className={`side-link ${isExternalActive ? "is-active" : ""}`}>
          {content}
        </a>
      );
    }
    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.end}
        className={({ isActive }) => `side-link ${isActive ? "is-active" : ""}`}
      >
        {content}
      </NavLink>
    );
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <NavLink to="/" className="brand" aria-label="Standard Scanlate — на главную">
          <span className="brand-mark" aria-hidden="true">
            漫
          </span>
          <span className="brand-text">
            <strong>Standard Scanlate</strong>
            <small>трекер · библиотека · перевод</small>
          </span>
        </NavLink>

        <nav className="side-nav" aria-label="Основная навигация">
          {MAIN_NAV.map(renderLink)}
          <div className="side-section-label">Пайплайн</div>
          {PIPELINE_NAV.map(renderLink)}
          <div className="side-nav-spacer" />
          {FOOT_NAV.map(renderLink)}
        </nav>

        <div className="sidebar-foot">
          <div className="sidebar-note">
            <span className="live-dot" />
            <div>
              <strong>Локальный режим</strong>
              <span>Данные, raw и результаты остаются на этом компьютере</span>
            </div>
          </div>
        </div>
      </aside>

      <main
        className={`main-content ${isEmbed ? "main-content-embed" : ""} ${
          isReviewReader ? "main-content-review-reader" : ""
        }`}
      >
        <Outlet />
      </main>
      <ChangelogModal />
    </div>
  );
}
