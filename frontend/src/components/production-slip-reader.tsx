// "Đọc phiếu": a vision model copies the photographed slip into the receiving grid. It only fills the form;
// the person checks it and runs the usual preview and confirmation. Which models exist is set on the server.
import { useMutation, useQuery } from '@tanstack/react-query'
import { ScanText } from 'lucide-react'
import { useState } from 'react'
import { get, upload } from '../lib/api'
import { SIZES, type Size } from './production-model'
import { blankLine, normCode, type SheetLine } from './production-receiving-sheet'
import { Button, ErrorBox, Notice, Select, useConfirm } from './ui'

interface OcrModel { id: string; label: string; note: string }
export interface SlipReading {
  supplier: string; slip_no: string; receipt_date: string; checked_at: string; inspectors: string[]; note: string
  lines: { bag: string; sku: string; color: string; note: string; qty: Record<Size, number>; unsure: string[] }[]
  warnings: string[]
}

export const linesFromReading = (r: SlipReading): SheetLine[] => r.lines.map((l) => ({
  ...blankLine(), bag: l.bag, sku: normCode(l.sku), color: l.color, note: l.note, unsure: l.unsure,
  qty: Object.fromEntries(SIZES.map((s) => [s, l.qty[s] ? String(l.qty[s]) : ''])) as Record<Size, string>,
}))

const LAST_MODEL = 'comsflow.ocr-model'
const lastModel = () => { try { return localStorage.getItem(LAST_MODEL) ?? '' } catch { return '' } }

export function SlipReader({ photos, hasData, onRead }: { photos: File[]; hasData: boolean; onRead: (r: SlipReading) => void }) {
  const models = useQuery({ queryKey: ['production', 'ocr-models'], queryFn: () => get<OcrModel[]>('/production/incoming-ocr/models') })
  const [picked, setPicked] = useState(lastModel)
  const [ask, askDialog] = useConfirm()
  const list = models.data ?? []
  const model = list.find((m) => m.id === picked) ?? list[0]
  const read = useMutation({
    mutationFn: (id: string) => {
      const data = new FormData()
      data.append('model', id)
      photos.forEach((p) => data.append('images', p))
      return upload<SlipReading>('/production/incoming-ocr', data)
    },
    onSuccess: onRead,
  })
  const choose = (id: string) => { setPicked(id); read.reset(); try { localStorage.setItem(LAST_MODEL, id) } catch { /* private mode */ } }
  const start = () => {
    const run = () => read.mutate(model!.id)
    if (hasData) ask({ title: 'Ghi đè các dòng đã nhập?', body: 'Nội dung đọc từ ảnh sẽ thay toàn bộ các dòng trong bảng.', confirmLabel: 'Đọc và thay', onConfirm: run })
    else run()
  }

  if (models.isLoading) return null
  if (models.error) return <ErrorBox error={models.error} />
  if (!model) return <p className="text-[13px] text-ink-500">Đọc phiếu tự động chưa bật: cần thêm key của một model đọc ảnh vào cấu hình máy chủ.</p>
  const unsure = read.data?.lines.filter((l) => l.unsure.length).length ?? 0

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <Select value={model.id} onChange={choose} prefix="Model" label="Model đọc phiếu" options={list.map((m) => ({ value: m.id, label: m.label }))} />
        <Button type="button" variant="secondary" disabled={!photos.length} loading={read.isPending} onClick={start}><ScanText className="h-4 w-4" />Đọc phiếu</Button>
        <span className="text-[13px] text-ink-500" role="status">{read.isPending ? 'Đang đọc, có thể mất đến một phút…' : photos.length ? model.note : 'Chọn ảnh phiếu trước.'}</span>
      </div>
      <ErrorBox error={read.error} />
      {read.data && (
        <Notice tone={unsure || read.data.warnings.length ? 'warning' : 'info'}>
          Đã điền {read.data.lines.length} dòng từ ảnh. <b>Đối chiếu từng ô với phiếu giấy trước khi xem trước.</b>
          {unsure > 0 && ` ${unsure} dòng có ô đọc chưa chắc (khoanh viền cam).`}
          {read.data.warnings.length > 0 && <ul className="mt-1 list-disc pl-5">{read.data.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
        </Notice>
      )}
      {askDialog}
    </div>
  )
}
