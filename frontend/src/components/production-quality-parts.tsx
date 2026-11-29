// Shared pieces of the sample / QC / defect screens: capabilities, documents, retry-safe writes.
import { useQueryClient } from '@tanstack/react-query'
import { FileText, Upload } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'
import { ApiError, session } from '../lib/api'
import { newId } from './production-model'
import { saveFile, useAuthImage, useLookups } from './production-parts'
import type { FileInfo } from './production-quality-model'
import { Button, Modal, Spinner } from './ui'

/** What the signed-in person may do. The server re-checks every write. */
export function useCapabilities(): (capability: string) => boolean {
  const caps = useLookups().data?.capabilities
  return (capability) => !!caps?.includes(capability)
}

async function send<T>(path: string, init: RequestInit & { headers?: Record<string, string> }): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers ?? {}) }
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.workspace) headers['X-Workspace-Id'] = session.workspace
  const res = await fetch(`/api${path}`, { ...init, headers })
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const detail = data?.detail
    throw new ApiError(res.status, typeof detail === 'string' ? detail : detail?.message ?? `Lỗi ${res.status}`, detail)
  }
  return data as T
}

/**
 * POST with an Idempotency-Key. The key is kept while the request content stays the same, so pressing the button again
 * after a lost answer can never book the same thing twice; it changes only when the content changes.
 */
export function useKeyedPost<T = unknown>(): (path: string, body: unknown) => Promise<T> {
  const held = useRef(new Map<string, string>())
  return async (path, body) => {
    const content = `${path} ${JSON.stringify(body)}`
    let key = held.current.get(content)
    if (!key) held.current.set(content, (key = newId()))
    const result = await send<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key }, body: JSON.stringify(body) })
    held.current.delete(content)
    return result
  }
}

export const sendForm = <T,>(path: string, form: FormData) => send<T>(path, { method: 'POST', body: form })

/** Refresh every production list after a write. A failed refresh never means the write failed. */
export function useRefresh(): () => void {
  const qc = useQueryClient()
  return () => { void qc.invalidateQueries({ queryKey: ['production'] }) }
}

export function FileTile({ file, onRemove }: { file: FileInfo; onRemove?: () => void }) {
  const image = file.mime.startsWith('image/')
  const src = useAuthImage(image ? file.url : null)
  const [open, setOpen] = useState(false)
  return (
    <div className="w-24 min-w-0">
      <button type="button" onClick={() => (image ? setOpen(true) : void saveFile(file.url, file.name))} aria-label={`Mở ${file.name}`}
        className="flex h-24 w-24 items-center justify-center overflow-hidden rounded-lg border border-ink-100 bg-ink-50">
        {image ? (src ? <img src={src} alt={file.name} className="h-full w-full object-cover" /> : <Spinner label="" />) : <FileText className="h-7 w-7 text-ink-500" />}
      </button>
      <div className="mt-0.5 truncate text-[11px] text-ink-500" title={`${file.name} · SHA-256 ${file.sha256}`}>{file.color ? `${file.color} · ` : ''}{file.name}</div>
      {onRemove && <button type="button" className="text-[11px] text-rose-700 underline" onClick={onRemove}>Gỡ khỏi bản nháp</button>}
      <Modal open={open} wide title={file.name} onClose={() => setOpen(false)}>
        {src && <img src={src} alt={file.name} className="mx-auto max-h-[70vh] max-w-full" />}
        <Button type="button" size="sm" variant="secondary" className="mt-2" onClick={() => void saveFile(file.url, file.name)}>Tải tệp gốc</Button>
      </Modal>
    </div>
  )
}

export function Files({ files, onRemove, empty = 'Chưa có tệp.' }: { files: FileInfo[]; onRemove?: (f: FileInfo) => void; empty?: string }) {
  if (!files.length) return <p className="text-xs text-ink-500">{empty}</p>
  return <div className="flex flex-wrap gap-2">{files.map((f) => <FileTile key={f.id} file={f} onRemove={onRemove ? () => onRemove(f) : undefined} />)}</div>
}

/** A button that opens the file picker and hands over the chosen files (max 4 per upload). */
export function PickFiles({ label, onPick, accept = 'image/jpeg,image/png,image/webp', disabled }: { label: string; onPick: (files: File[]) => void; accept?: string; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null)
  return (
    <>
      <Button type="button" size="sm" variant="secondary" disabled={disabled} onClick={() => input.current?.click()}><Upload className="h-3.5 w-3.5" />{label}</Button>
      <input ref={input} type="file" multiple accept={accept} className="hidden" aria-label={label}
        onChange={(e) => { const list = [...(e.target.files ?? [])].slice(0, 4); e.target.value = ''; if (list.length) onPick(list) }} />
    </>
  )
}

export const filesForm = (files: File[], fields: Record<string, string | number>): FormData => {
  const form = new FormData()
  files.forEach((f) => form.append('files', f))
  Object.entries(fields).forEach(([k, v]) => form.append(k, String(v)))
  return form
}

export function Tabs<K extends string>({ value, onChange, tabs }: { value: K; onChange: (k: K) => void; tabs: [K, ReactNode][] }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-1">
      {tabs.map(([k, label]) => <Button key={k} type="button" role="tab" aria-selected={value === k} size="sm" variant={value === k ? 'primary' : 'secondary'} onClick={() => onChange(k)}>{label}</Button>)}
    </div>
  )
}

export const History = ({ rows }: { rows: { id: number; action: string; actor: string; reason: string; at: string }[] }) => (
  <ol className="space-y-1 text-xs">
    {rows.map((r) => <li key={r.id} className="rounded-lg border border-ink-100 px-3 py-1.5"><b>{r.action}</b> <span className="text-ink-500">· {new Date(r.at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })} · {r.actor}{r.reason && ` · ${r.reason}`}</span></li>)}
  </ol>
)
