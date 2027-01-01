"use client"

// manga_ui/components/control-center/settings-fonts-tab.tsx
// Вкладка «Шрифты»: стандартные шрифты по умолчанию для речи, мыслей, текста и SFX.

import { Type } from "lucide-react"
import { useMangaFonts, withCurrentFontOption } from "@/lib/manga-fonts"
import type { GlobalSettingsDraft } from "@/components/control-center/use-global-settings-draft"
import { PanelHeader, SettingsCard } from "@/components/control-center/primitives"

export function SettingsFontsTab({ draft }: { draft: GlobalSettingsDraft }) {
  const {
    fontBubble,
    setFontBubble,
    fontThought,
    setFontThought,
    fontFreeText,
    setFontFreeText,
    fontSfx,
    setFontSfx,
  } = draft
  const mangaFonts = useMangaFonts()
  const fontsBubble = withCurrentFontOption(mangaFonts, fontBubble)
  const fontsThought = withCurrentFontOption(mangaFonts, fontThought)
  const fontsFreeText = withCurrentFontOption(mangaFonts, fontFreeText)
  const fontsSfx = withCurrentFontOption(mangaFonts, fontSfx)

  return (
    <div>
      <PanelHeader
        title="Шрифты"
        description="Шрифты по умолчанию для новых блоков. Список формируется из файлов в папке fonts/ в корне проекта."
      />

      <div className="cc-stack">
        <SettingsCard
          icon={Type}
          tone="accent"
          title="Стандартный шрифт по типу бабла"
          description={
            <>
              Положите свои <span className="cc-mono">.ttf</span> /{" "}
              <span className="cc-mono">.otf</span> / <span className="cc-mono">.woff</span> /{" "}
              <span className="cc-mono">.woff2</span> в папку{" "}
              <span className="cc-mono">fonts/</span> и обновите страницу — они появятся в списках.
            </>
          }
        >
          {mangaFonts.every((font) => font.id === "__system__") ? (
            <div className="cc-banner-info" style={{ marginTop: 10 }}>
              Файлы шрифтов не найдены — используется системный шрифт. В релиз шрифты не входят:
              добавьте свои файлы в папку fonts/ и перезагрузите страницу.
            </div>
          ) : null}

          <div className="cc-font-grid">
            <label className="cc-font-field">
              <span>
                <span className="cc-dot is-green" />
                Речь (тип 0)
              </span>
              <select
                value={fontBubble}
                onChange={(e) => setFontBubble(e.target.value)}
                className="cc-select"
              >
                {fontsBubble.map((font) => (
                  <option key={font.id} value={font.id}>
                    {font.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="cc-font-field">
              <span>
                <span className="cc-dot is-blue" />
                Мысли (тип 1)
              </span>
              <select
                value={fontThought}
                onChange={(e) => setFontThought(e.target.value)}
                className="cc-select"
              >
                {fontsThought.map((font) => (
                  <option key={font.id} value={font.id}>
                    {font.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="cc-font-field">
              <span>
                <span className="cc-dot is-purple" />
                Текст (тип 2)
              </span>
              <select
                value={fontFreeText}
                onChange={(e) => setFontFreeText(e.target.value)}
                className="cc-select"
              >
                {fontsFreeText.map((font) => (
                  <option key={font.id} value={font.id}>
                    {font.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="cc-font-field">
              <span>
                <span className="cc-dot is-amber" />
                SFX (тип 3)
              </span>
              <select
                value={fontSfx}
                onChange={(e) => setFontSfx(e.target.value)}
                className="cc-select"
              >
                {fontsSfx.map((font) => (
                  <option key={font.id} value={font.id}>
                    {font.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </SettingsCard>
      </div>
    </div>
  )
}
