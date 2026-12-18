import { useEffect, useState } from "react";
import { Icon } from "./Icon";

interface EmbedFrameProps {
  title: string;
  subtitle?: string;
  src: string;
}

/** Встроенный раздел (редактор перевода, студия ретуши) в общей оболочке. */
export function EmbedFrame({ title, subtitle, src }: EmbedFrameProps) {
  const [reloadKey, setReloadKey] = useState(0);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
  }, [src]);

  const separator = src.includes("?") ? "&" : "?";
  const iframeSrc = reloadKey > 0 ? `${src}${separator}embed_reload=${reloadKey}` : src;

  return (
    <div className="embed-page">
      <div className="embed-bar">
        <div className="embed-title">
          <strong>{title}</strong>
          {subtitle ? <span>{subtitle}</span> : null}
        </div>
        <div className="embed-actions">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setLoading(true);
              setReloadKey((value) => value + 1);
            }}
          >
            <Icon name="refresh" size={14} />
            Обновить
          </button>
          <a className="btn btn-sm" href={src} target="_blank" rel="noreferrer">
            <Icon name="external" size={14} />
            В новой вкладке
          </a>
        </div>
      </div>
      <div className="embed-body">
        {loading ? (
          <div className="embed-loading">
            <span className="spinner" aria-hidden="true" />
            <span>Загружаем раздел…</span>
          </div>
        ) : null}
        <iframe
          key={`${src}#${reloadKey}`}
          className="embed-frame"
          src={iframeSrc}
          title={title}
          allow="clipboard-read; clipboard-write; fullscreen"
          onLoad={() => setLoading(false)}
        />
      </div>
    </div>
  );
}
