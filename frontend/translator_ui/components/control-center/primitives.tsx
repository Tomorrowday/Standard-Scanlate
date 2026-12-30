"use client"

// manga_ui/components/control-center/primitives.tsx
// Общие примитивы нового оформления центра управления: заголовок вкладки,
// карточки настроек, тумблеры, сегментные переключатели, слайдеры и пресеты.

import type { ReactNode } from "react"
import type { LucideIcon } from "lucide-react"

export type Tone = "accent" | "green" | "blue" | "amber" | "red"

function toneClass(tone: Tone): string {
  return tone === "accent" ? "" : `is-${tone}`
}

export function PanelHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className="cc-panel-head">
      <div>
        <h2>{title}</h2>
        {description ? <p>{description}</p> : null}
      </div>
      {actions ? <div className="cc-panel-actions">{actions}</div> : null}
    </div>
  )
}

export function SettingsCard({
  icon: Icon,
  tone = "accent",
  title,
  description,
  control,
  children,
}: {
  icon?: LucideIcon
  tone?: Tone
  title: ReactNode
  description?: ReactNode
  control?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="cc-card">
      <div className="cc-card-head">
        <div className="cc-card-title-wrap">
          {Icon ? (
            <span className={`cc-card-icon ${toneClass(tone)}`}>
              <Icon size={16} strokeWidth={2} />
            </span>
          ) : null}
          <div>
            <div className="cc-card-title">{title}</div>
            {description ? <div className="cc-card-desc">{description}</div> : null}
          </div>
        </div>
        {control ? <div className="cc-card-control">{control}</div> : null}
      </div>
      {children}
    </div>
  )
}

export function ToggleSwitch({
  checked,
  onChange,
  label,
  disabled = false,
}: {
  checked: boolean
  onChange: (value: boolean) => void
  label: string
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="cc-toggle"
      title={label}
    >
      <span className="cc-toggle-knob" />
    </button>
  )
}

export function SegmentedControl<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: T
  options: Array<{ value: T; label: string }>
  onChange: (value: T) => void
  ariaLabel?: string
}) {
  return (
    <div className="cc-segmented" role="group" aria-label={ariaLabel}>
      {options.map((option) => {
        const active = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(option.value)}
            className={`cc-seg-btn ${active ? "is-active" : ""}`}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}

export function SliderRow({
  label,
  value,
  display,
  min,
  max,
  step,
  onChange,
  disabled = false,
  ariaLabel,
}: {
  label?: string
  value: number
  display: string
  min: number
  max: number
  step: number
  onChange: (value: number) => void
  disabled?: boolean
  ariaLabel?: string
}) {
  return (
    <div className="cc-slider-row">
      {label ? <span className="cc-slider-label">{label}</span> : null}
      <input
        type="range"
        className="cc-range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(Number(e.target.value))}
        aria-label={ariaLabel ?? label}
      />
      <span className="cc-value">{display}</span>
    </div>
  )
}

export function PresetButtons({
  presets,
  isActive,
  onSelect,
  disabled = false,
}: {
  presets: Array<{ label: string; value: number }>
  isActive: (value: number) => boolean
  onSelect: (value: number) => void
  disabled?: boolean
}) {
  return (
    <div className="cc-presets">
      {presets.map((preset) => (
        <button
          key={preset.label}
          type="button"
          disabled={disabled}
          onClick={() => onSelect(preset.value)}
          className={`cc-preset ${isActive(preset.value) ? "is-active" : ""}`}
        >
          {preset.label}
        </button>
      ))}
    </div>
  )
}

export function SliderField({
  label,
  hint,
  children,
}: {
  label: ReactNode
  hint?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="cc-field-row">
      <div className="cc-field-label">
        <span>{label}</span>
        {hint ? <small>{hint}</small> : null}
      </div>
      <div className="cc-field-control">{children}</div>
    </div>
  )
}

export function SubToggleRow({
  label,
  tone = "accent",
  checked,
  onChange,
}: {
  label: string
  tone?: Tone
  checked: boolean
  onChange: (value: boolean) => void
}) {
  return (
    <div className="cc-row">
      <div className="cc-row-label">
        <span className={`cc-dot ${toneClass(tone)}`} />
        <span>{label}</span>
      </div>
      <ToggleSwitch checked={checked} onChange={onChange} label={label} />
    </div>
  )
}

export function CleanMethodRow({
  label,
  tone = "accent",
  useLama,
  onToggle,
}: {
  label: string
  tone?: Tone
  useLama: boolean
  onToggle: (value: boolean) => void
}) {
  const modeLabel = useLama ? "LaMa" : "White"
  return (
    <div className="cc-row">
      <div className="cc-row-label">
        <span className={`cc-dot ${toneClass(tone)}`} />
        <span>{label}</span>
      </div>
      <div className="cc-row-controls">
        <span className={`cc-method-label ${useLama ? "is-lama" : "is-white"}`}>
          {modeLabel}
        </span>
        <ToggleSwitch
          checked={useLama}
          onChange={onToggle}
          label={`${label}: ${modeLabel}`}
        />
      </div>
    </div>
  )
}
