import { Info } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

const WIDTH = 264

/** The "i" next to a number: opens on hover, keyboard focus and tap; Esc or tapping elsewhere closes it. */
export function InfoTip({ label, children }: { label: string; children: ReactNode }) {
  const id = useId()
  const ref = useRef<HTMLButtonElement>(null)
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null)
  const show = useCallback(() => {
    const r = ref.current?.getBoundingClientRect()
    if (!r) return
    const left = Math.max(8, Math.min(r.left + r.width / 2 - WIDTH / 2, window.innerWidth - WIDTH - 8))
    setPos({ top: r.bottom + 6, left })
  }, [])
  const hide = useCallback(() => setPos(null), [])

  useEffect(() => {
    if (!pos) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); hide() } }
    const outside = (e: Event) => { if (!ref.current?.contains(e.target as Node)) hide() }
    window.addEventListener('keydown', key, true)
    window.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', hide, true)
    return () => { window.removeEventListener('keydown', key, true); window.removeEventListener('pointerdown', outside); window.removeEventListener('scroll', hide, true) }
  }, [pos, hide])

  return (
    <>
      <button ref={ref} type="button" aria-label={`Giải thích: ${label}`} aria-describedby={pos ? id : undefined}
        onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide} onClick={(e) => { e.stopPropagation(); e.preventDefault(); show() }}
        className="relative z-10 grid h-6 w-6 shrink-0 place-items-center rounded-full text-ink-500 hover:bg-muted hover:text-ink-900 max-md:h-8 max-md:w-8">
        <Info className="h-4 w-4" aria-hidden />
      </button>
      {pos && createPortal(
        <div id={id} role="tooltip" style={{ top: pos.top, left: pos.left, width: WIDTH }}
          className="pointer-events-none fixed z-[70] rounded-lg bg-ink-900 px-3 py-2 text-left text-xs font-normal normal-case leading-relaxed text-white shadow-md">{children}</div>,
        document.body,
      )}
    </>
  )
}
