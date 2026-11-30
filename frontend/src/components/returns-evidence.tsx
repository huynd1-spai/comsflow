/** Evidence files of a return case or a hand-over session (photos, signed notes, short videos). */
import { useMutation } from '@tanstack/react-query'
import { Download, Paperclip } from 'lucide-react'
import { useRef, useState } from 'react'
import { upload } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Button, ErrorBox } from './ui'
import { downloadFile, type Media } from './returns-model'

export function EvidenceList({ media, owner, canUpload, onUploaded }: {
  media: Media[]; owner: { case_id?: string; session_id?: string }; canUpload: boolean; onUploaded: () => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<unknown>(null)
  const send = useMutation({ meta: { success: 'Đã tải bằng chứng lên.' },
    mutationFn: async (files: File[]) => {
      for (const file of files) {
        const fd = new FormData()
        fd.append('file', file)
        if (owner.case_id) fd.append('case_id', owner.case_id)
        if (owner.session_id) fd.append('session_id', owner.session_id)
        await upload('/returns/media', fd)
      }
    },
    onSettled: () => { if (input.current) input.current.value = ''; onUploaded() },
  })
  return (
    <div className="space-y-2 text-sm">
      {media.length === 0 ? <p className="text-ink-500">Chưa có bằng chứng.</p> : (
        <ul className="divide-y divide-ink-100">
          {media.map((m) => (
            <li key={m.id} className="flex items-center justify-between gap-2 py-1.5">
              <span className="min-w-0 truncate"><Paperclip className="mr-1 inline h-3.5 w-3.5" />{m.filename} <span className="text-ink-500">({fmtNum(Math.max(1, Math.round(m.size / 1024)))} KB)</span></span>
              <Button size="sm" variant="ghost" aria-label={`Tải ${m.filename}`} onClick={() => { setError(null); downloadFile(`/returns/media/${m.id}`, m.filename).catch(setError) }}><Download className="h-4 w-4" /></Button>
            </li>
          ))}
        </ul>
      )}
      {canUpload && (
        <label className="field block">
          <span>Thêm ảnh JPEG/PNG/WEBP, PDF hoặc video MP4/WEBM (tối đa 50 MB mỗi tệp)</span>
          <input ref={input} type="file" multiple accept="image/jpeg,image/png,image/webp,application/pdf,video/mp4,video/webm" disabled={send.isPending}
            onChange={(e) => { const files = [...(e.target.files ?? [])]; if (files.length) send.mutate(files) }} />
        </label>
      )}
      {send.isPending && <p className="text-ink-500">Đang tải lên…</p>}
      <ErrorBox error={send.error ?? error} />
    </div>
  )
}
