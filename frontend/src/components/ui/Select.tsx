// Dropdown with type-to-search, single or multiple choice. The list is drawn on <body> so tables and dialogs cannot clip it.
import clsx from 'clsx'
import { Check, ChevronDown } from 'lucide-react'
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { matches } from '../production-model'

export interface SelectOption { value: string; label: string; hint?: string; lead?: ReactNode }

interface Shared {
  options: SelectOption[]
  /** Short caption inside the button, e.g. "Xưởng". */
  prefix?: string
  /** Accessible name; defaults to the prefix. */
  label?: string
  placeholder?: string
  /** Show a search box. On by default for long lists. */
  search?: boolean
  /** Full-width form control instead of a compact filter button. */
  block?: boolean
  disabled?: boolean
  invalid?: boolean
  className?: string
}
type Single = Shared & { multiple?: false; value: string; onChange: (v: string) => void; /** Lets the typed text be used when it is not in the list. */ create?: (text: string) => string }
type Multi = Shared & { multiple: true; value: string[]; onChange: (v: string[]) => void; create?: undefined }

export function Select(props: Single | Multi) {
  const { options, prefix, label, placeholder, block, disabled, invalid, className, create } = props
  const search = props.search ?? (options.length > 8 || !!create)
  const chosen = options.filter((o) => (props.multiple ? props.value.includes(o.value) : o.value === props.value))
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [cursor, setCursor] = useState(0)
  const [place, setPlace] = useState<CSSProperties>({ visibility: 'hidden' })
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const id = useId()

  const found = text ? options.filter((o) => matches(`${o.label} ${o.hint ?? ''}`, text)) : options
  const typed = text.trim()
  const extra = create && typed && !options.some((o) => o.label.toLowerCase() === typed.toLowerCase()) ? [{ value: typed, label: create(typed) } as SelectOption] : []
  const shown = [...found, ...extra]

  const close = useCallback((focus: boolean) => {
    setOpen(false); setText(''); setPlace({ visibility: 'hidden' })
    if (focus) trigger.current?.focus()
  }, [])
  // leaving a list that accepts new names keeps what was typed, as a plain input would
  const keepTyped = useRef(() => {})
  useEffect(() => {
    keepTyped.current = () => {
      if (props.multiple || !create || !typed) return
      props.onChange(options.find((o) => o.label.toLowerCase() === typed.toLowerCase())?.value ?? typed)
    }
  })
  const [moves, setMoves] = useState(0)
  const show = () => {
    if (disabled) return
    setCursor(Math.max(0, options.findIndex((o) => (props.multiple ? props.value.includes(o.value) : o.value === props.value))))
    setOpen(true)
  }
  const pick = (o: SelectOption | undefined) => {
    if (!o) return
    if (props.multiple) props.onChange(props.value.includes(o.value) ? props.value.filter((v) => v !== o.value) : [...props.value, o.value])
    else { props.onChange(o.value); close(true) }
  }

  useLayoutEffect(() => {
    if (!open || !trigger.current || !panel.current) return
    const r = trigger.current.getBoundingClientRect()
    const height = panel.current.offsetHeight
    const width = Math.min(Math.max(r.width, 224), 360, window.innerWidth - 16)
    const above = r.bottom + height + 8 > window.innerHeight && r.top > height + 8
    setPlace({ width: Math.max(width, Math.min(r.width, window.innerWidth - 16)), left: Math.max(8, Math.min(r.left, window.innerWidth - width - 8)), top: above ? r.top - height - 6 : r.bottom + 6 })
  }, [open, shown.length, moves])

  // focus only once the panel is placed (a hidden element cannot take focus)
  const placed = open && place.visibility !== 'hidden'
  useEffect(() => { if (placed) (panel.current?.querySelector('input') ?? list.current)?.focus({ preventScroll: true }) }, [placed])
  useEffect(() => { if (placed) list.current?.querySelector('[data-cursor="true"]')?.scrollIntoView({ block: 'nearest' }) }, [placed, cursor])

  useEffect(() => {
    if (!open) return
    const outside = (e: Event) => { const t = e.target as Node; if (!panel.current?.contains(t) && !trigger.current?.contains(t)) { keepTyped.current(); close(false) } }
    // follow the button rather than close: a phone keyboard resizes and scrolls the page as soon as the search box is focused
    const moved = (e: Event) => { if (!panel.current?.contains(e.target as Node)) setMoves((n) => n + 1) }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', moved, true)
    window.addEventListener('resize', moved)
    return () => { window.removeEventListener('pointerdown', outside); window.removeEventListener('scroll', moved, true); window.removeEventListener('resize', moved) }
  }, [open, close])

  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setCursor((c) => (shown.length ? (c + 1) % shown.length : 0)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setCursor((c) => (shown.length ? (c - 1 + shown.length) % shown.length : 0)) }
    else if (e.key === 'Enter') { e.preventDefault(); pick(shown[cursor]) }
    // stopPropagation: Escape closes the list only, not the dialog behind it
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true) }
    else if (e.key === 'Tab') { keepTyped.current(); close(true) }
  }

  const value = props.multiple
    ? chosen.length === 0 ? placeholder ?? 'Tất cả' : chosen.length === 1 ? chosen[0].label : `${chosen.length} đã chọn`
    : chosen[0]?.label ?? (props.value || placeholder || 'Chọn')
  const active = !block && (props.multiple ? props.value.length > 0 : false)

  return (
    <>
      <button ref={trigger} type="button" disabled={disabled} aria-haspopup="listbox" aria-expanded={open} aria-invalid={invalid || undefined}
        aria-label={`${label ?? prefix ?? ''}${label || prefix ? ': ' : ''}${value}`}
        onClick={() => (open ? close(false) : show())} onKeyDown={(e) => { if (!open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); show() } }}
        className={clsx('inline-flex max-w-full items-center gap-2 rounded-lg border bg-white pl-3 pr-2.5 text-left text-sm transition disabled:cursor-not-allowed disabled:bg-muted disabled:text-ink-500',
          block ? 'min-h-11 w-full' : 'min-h-10 max-md:min-h-11', open ? 'border-brand-600 ring-3 ring-brand-500/20' : invalid ? 'border-danger' : active ? 'border-brand-200 bg-brand-50' : 'border-ink-200 hover:border-ink-300', className)}>
        {prefix && <span className="shrink-0 text-ink-500">{prefix}</span>}
        {!props.multiple && chosen[0]?.lead}
        <span className={clsx('min-w-0 flex-1 truncate', chosen.length || (!props.multiple && props.value) ? 'font-semibold' : 'text-ink-500')}>{value}</span>
        <ChevronDown className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
      </button>
      {open && createPortal(
        <div ref={panel} style={place} onKeyDown={onKey} className="fixed z-[70] flex flex-col rounded-xl border border-ink-100 bg-white p-1.5 text-sm text-ink-800 shadow-[var(--shadow-pop,var(--shadow-xl))]">
          {search && <input role="combobox" aria-expanded aria-controls={id} aria-activedescendant={shown[cursor] ? `${id}-${cursor}` : undefined} aria-label={`Tìm trong danh sách ${label ?? prefix ?? ''}`}
            className="!mb-1.5 !min-h-9 !py-1" placeholder="Gõ để tìm" autoComplete="off" value={text} onChange={(e) => { setText(e.target.value); setCursor(0) }} />}
          <ul ref={list} id={id} role="listbox" tabIndex={-1} aria-activedescendant={!search && shown[cursor] ? `${id}-${cursor}` : undefined} aria-label={label ?? prefix} aria-multiselectable={props.multiple || undefined} className="scroll-thin max-h-72 overflow-y-auto outline-none">
            {shown.length === 0 && <li className="px-2.5 py-2 text-ink-500">Không có kết quả</li>}
            {shown.map((o, i) => {
              const on = props.multiple ? props.value.includes(o.value) : o.value === props.value
              return (
                <li key={o.value} id={`${id}-${i}`} role="option" aria-selected={on} data-cursor={i === cursor} onClick={(e) => { e.preventDefault(); pick(o) }} onMouseEnter={() => setCursor(i)}
                  className={clsx('flex min-h-10 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-1.5', i === cursor && 'bg-ink-50')}>
                  {props.multiple && <span className={clsx('grid h-[17px] w-[17px] shrink-0 place-items-center rounded-[5px] border-[1.5px] text-white', on ? 'border-brand-600 bg-brand-600' : 'border-ink-200')}>{on && <Check className="h-3 w-3" aria-hidden />}</span>}
                  {o.lead}
                  <span className={clsx('min-w-0 flex-1', on && 'font-semibold')}>{o.label}{o.hint && <span className="block text-xs font-normal leading-snug text-ink-500">{o.hint}</span>}</span>
                  {!props.multiple && <Check className={clsx('h-4 w-4 shrink-0 text-brand-500', !on && 'invisible')} aria-hidden />}
                </li>
              )
            })}
          </ul>
        </div>,
        document.body,
      )}
    </>
  )
}

/** ``['A', 'B']`` → options, with an optional "all" entry whose value is empty. */
export const toOptions = (values: readonly string[] | undefined, all?: string): SelectOption[] =>
  [...(all ? [{ value: '', label: all }] : []), ...(values ?? []).map((v) => ({ value: v, label: v }))]
