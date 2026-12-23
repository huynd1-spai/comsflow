import clsx from 'clsx'
import { AlertCircle } from 'lucide-react'
import { Children, isValidElement, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'

type Control = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement

function messageFor(el: Control): string {
  const v = el.validity
  if (v.valueMissing) return el.type === 'checkbox' ? 'Vui lòng đánh dấu mục này.' : el.tagName === 'SELECT' ? 'Vui lòng chọn một mục.' : 'Vui lòng nhập trường này.'
  if (v.typeMismatch) return el.type === 'email' ? 'Email chưa đúng định dạng, ví dụ ten@congty.vn.' : 'Giá trị chưa đúng định dạng.'
  if (v.tooShort) return `Cần ít nhất ${(el as HTMLInputElement).minLength} ký tự.`
  if (v.rangeUnderflow) return `Giá trị nhỏ nhất là ${(el as HTMLInputElement).min}.`
  if (v.rangeOverflow) return `Giá trị lớn nhất là ${(el as HTMLInputElement).max}.`
  if (v.stepMismatch) return 'Giá trị chưa đúng bước nhập.'
  if (v.badInput) return 'Giá trị nhập chưa hợp lệ.'
  return el.validationMessage || 'Giá trị chưa hợp lệ.'
}

const isRequired = (children: ReactNode): boolean =>
  Children.toArray(children).some((c) => isValidElement(c) && !!(c.props as { required?: boolean }).required)

/**
 * Label above the control, a star on required fields, a hint below, and the validation message right under the field.
 * Browser validation is shown here instead of in a floating bubble. Nothing the user typed is cleared.
 */
export function Field({ label, hint, error, required, children, className }:
  { label: string; hint?: ReactNode; error?: ReactNode; required?: boolean; children: ReactNode; className?: string }) {
  const id = useId()
  const [native, setNative] = useState('')
  const text = label.replace(/\s*\*$/, '')
  const star = required || text !== label || isRequired(children)
  const message = error || native
  const box = useRef<HTMLLabelElement>(null)

  // A message from the screen's own rules also marks the control; the first one of the form gets the focus.
  useEffect(() => {
    if (!error) return
    const control = box.current?.querySelector<Control>('input, select, textarea, button[aria-haspopup="listbox"]')
    if (!control) return
    control.setAttribute('aria-invalid', 'true')
    control.setAttribute('aria-describedby', id)
    const form = control.closest('form') ?? control.closest('[role="dialog"]')
    const frame = requestAnimationFrame(() => { if (form?.querySelector('[aria-invalid="true"]') === control) control.focus() })
    return () => { cancelAnimationFrame(frame); control.removeAttribute('aria-invalid'); control.removeAttribute('aria-describedby') }
  }, [error, id])

  const invalid = (e: FormEvent) => {
    e.preventDefault()
    const el = e.target as Control
    setNative(messageFor(el))
    el.setAttribute('aria-invalid', 'true')
    el.setAttribute('aria-describedby', id)
    // Bring the first problem of the form into view.
    if (el.form?.querySelector(':invalid') === el) el.focus()
  }
  const edited = (e: FormEvent) => {
    if (!native) return
    const el = e.target as Control
    el.removeAttribute('aria-invalid')
    el.removeAttribute('aria-describedby')
    setNative('')
  }

  return (
    <label ref={box} className={clsx('field block', className)} onInvalidCapture={invalid} onInputCapture={edited} onChangeCapture={edited}>
      <span>{text}{star && <><b className="ml-0.5 text-danger" aria-hidden>*</b><span className="sr-only"> (bắt buộc)</span></>}</span>
      {children}
      {message && <small id={id} role="alert" className="mt-1 flex items-start gap-1 text-xs font-medium text-danger"><AlertCircle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden />{message}</small>}
      {hint && <small className="mt-1 block text-xs text-ink-500">{hint}</small>}
    </label>
  )
}

/** The message of a screen's checks that belongs to one field: the first one containing every given part. */
export const problemOf = (problems: string[], ...parts: string[]): string | undefined => problems.find((m) => parts.every((part) => m.includes(part)))
