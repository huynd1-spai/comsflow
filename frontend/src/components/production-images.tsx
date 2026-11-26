// Inspection-slip photos: upload with date / category, viewer with zoom and rotate. Photos stay in the ERP database.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, RotateCw, ZoomIn, ZoomOut } from 'lucide-react'
import { useState } from 'react'
import { get, upload } from '../lib/api'
import { today, saveFile, useAuthImage, usePermissions } from './production-parts'
import { Button, ErrorBox, Field, Modal, Notice, Spinner } from './ui'

export const CATEGORIES = ['Phiếu kiểm hàng', 'Phiếu giao hàng', 'Biên bản đối soát', 'Khác']

export function ImageViewer({ id, name, onClose }: { id: string; name: string; onClose?: () => void }) {
  const src = useAuthImage(`/production/images/${id}/data`)
  const [zoom, setZoom] = useState(100)
  const [angle, setAngle] = useState(0)
  const body = (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1">
        <Button type="button" size="sm" variant="secondary" aria-label="Phóng to" onClick={() => setZoom((z) => Math.min(400, z + 25))}><ZoomIn className="h-4 w-4" /></Button>
        <Button type="button" size="sm" variant="secondary" aria-label="Thu nhỏ" onClick={() => setZoom((z) => Math.max(25, z - 25))}><ZoomOut className="h-4 w-4" /></Button>
        <Button type="button" size="sm" variant="secondary" aria-label="Xoay ảnh" onClick={() => setAngle((a) => (a + 90) % 360)}><RotateCw className="h-4 w-4" /></Button>
        <Button type="button" size="sm" variant="secondary" onClick={() => void saveFile(`/production/images/${id}/data`, name)}><Download className="h-4 w-4" />Tải ảnh gốc</Button>
        <span className="num text-xs text-ink-500">{zoom}%</span>
      </div>
      <div className="max-h-[65vh] overflow-auto rounded-lg border border-ink-100 bg-ink-50">
        {src ? <img src={src} alt={name} style={{ width: `${zoom}%`, maxWidth: 'none', transform: `rotate(${angle}deg)` }} /> : <Spinner label="Đang tải ảnh…" />}
      </div>
    </div>
  )
  return onClose ? <Modal open wide title={name} onClose={onClose}>{body}</Modal> : body
}

export function ImageUpload({ kind, targetId, defaultDate, onDone }: { kind: 'draft' | 'receipt'; targetId: string; defaultDate?: string; onDone?: () => void }) {
  const qc = useQueryClient()
  const [files, setFiles] = useState<File[]>([])
  const [day, setDay] = useState(defaultDate || today())
  const [category, setCategory] = useState(CATEGORIES[0])
  const [note, setNote] = useState('')
  const [done, setDone] = useState('')
  const [inputKey, setInputKey] = useState(0)
  const save = useMutation({
    mutationFn: () => {
      const form = new FormData()
      files.forEach((f) => form.append('images', f))
      Object.entries({ kind, target_id: targetId, inspection_date: day, category, note }).forEach(([k, v]) => form.append(k, v))
      return upload<{ added: number }>('/production/images', form)
    },
    onSuccess: (r) => {
      setFiles([]); setInputKey((k) => k + 1); setNote('')
      setDone(r.added ? `Đã lưu ${r.added} ảnh.` : 'Ảnh này đã có trong phiếu, không lưu thêm.')
      void qc.invalidateQueries({ queryKey: ['production'] }); onDone?.()
    },
  })
  return (
    <div className="space-y-2 rounded-lg border border-dashed border-ink-300 p-3">
      <div className="grid gap-2 sm:grid-cols-3">
        <Field label="Ảnh (tối đa 4 ảnh, 8 MB)"><input key={inputKey} type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={(e) => { setFiles([...(e.target.files ?? [])]); setDone('') }} /></Field>
        <Field label="Ngày kiểm trên phiếu"><input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></Field>
        <Field label="Loại chứng từ"><select value={category} onChange={(e) => setCategory(e.target.value)}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></Field>
      </div>
      <Field label="Ghi chú"><input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} /></Field>
      <Button type="button" size="sm" variant="secondary" disabled={!files.length} loading={save.isPending} onClick={() => save.mutate()}>Lưu thêm ảnh phiếu kiểm</Button>
      {done && <Notice tone="success">{done}</Notice>}
      <ErrorBox error={save.error} />
    </div>
  )
}

export interface ArchiveImage {
  id: string; name: string; bytes: number; source: 'manual' | 'json' | 'direct'; state: string; code: string
  target: { kind: 'draft' | 'receipt'; id: string }; inspection_date: string; date_source: string; category: string; note: string; version: number
  uploader: string; supplier: string; products: string[]; colors: string[]; orders: { id: string; code: string }[]; can_write: boolean; can_open_draft: boolean
}
export interface Archive { images: ArchiveImage[]; total: number; slips: number; bytes: number; page: number; page_size: number; months: { month: string; count: number }[]; categories: string[] }

/** Photos attached to one slip or one direct receipt, with the upload box for people who may receive goods. */
export function Attachments({ kind, targetId, defaultDate }: { kind: 'draft' | 'receipt'; targetId: string; defaultDate?: string }) {
  const perms = usePermissions()
  const [open, setOpen] = useState<{ id: string; name: string } | null>(null)
  const q = useQuery({ queryKey: ['production', 'images', 'target', targetId], queryFn: () => get<Archive>('/production/images', { target_id: targetId }) })
  return (
    <div className="space-y-2">
      <ErrorBox error={q.error} />
      {q.data && q.data.images.length === 0 && <p className="text-sm text-ink-500">Chưa có ảnh đính kèm.</p>}
      <ul className="flex flex-wrap gap-2">{q.data?.images.map((i) => <li key={i.id}><Button type="button" size="sm" variant="secondary" onClick={() => setOpen(i)}>{i.name} · {i.category}</Button></li>)}</ul>
      {perms.receive && <ImageUpload kind={kind} targetId={targetId} defaultDate={defaultDate} />}
      {open && <ImageViewer id={open.id} name={open.name} onClose={() => setOpen(null)} />}
    </div>
  )
}
