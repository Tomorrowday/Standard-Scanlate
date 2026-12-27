"use client"

// manga_ui/components/image-viewer/text-antialiasing-defs.tsx
// SVG-фильтры для DOM-превью режимов сглаживания None и Sharp.
// Должны быть смонтированы один раз на странице (ImageViewer).

import {
  CRISP_ALPHA_EXPONENT,
  SHARP_ALPHA_EXPONENT,
  TEXT_ANTIALIASING_FILTER_IDS,
} from "@/lib/typeset/text-antialiasing"

export function TextAntialiasingDefs() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="0"
      height="0"
      className="pointer-events-none absolute h-0 w-0 overflow-hidden"
    >
      <defs>
        <filter
          id={TEXT_ANTIALIASING_FILTER_IDS.none}
          x="-25%"
          y="-25%"
          width="150%"
          height="150%"
          colorInterpolationFilters="sRGB"
        >
          <feComponentTransfer>
            <feFuncA type="discrete" tableValues="0 1" />
          </feComponentTransfer>
        </filter>
        <filter
          id={TEXT_ANTIALIASING_FILTER_IDS.crisp}
          x="-25%"
          y="-25%"
          width="150%"
          height="150%"
          colorInterpolationFilters="sRGB"
        >
          <feComponentTransfer>
            <feFuncA
              type="gamma"
              amplitude="1"
              exponent={CRISP_ALPHA_EXPONENT}
              offset="0"
            />
          </feComponentTransfer>
        </filter>
        <filter
          id={TEXT_ANTIALIASING_FILTER_IDS.sharp}
          x="-25%"
          y="-25%"
          width="150%"
          height="150%"
          colorInterpolationFilters="sRGB"
        >
          <feComponentTransfer>
            <feFuncA
              type="gamma"
              amplitude="1"
              exponent={SHARP_ALPHA_EXPONENT}
              offset="0"
            />
          </feComponentTransfer>
        </filter>
      </defs>
    </svg>
  )
}
