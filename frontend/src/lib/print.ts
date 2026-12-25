import { toast } from '../components/ui'

export const esc = (v: unknown): string => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

const STYLE = `body{font:13px/1.45 Roboto,Arial,system-ui,sans-serif;color:#1f2937;margin:22px}h1{font-size:18px;margin:0 0 4px;text-align:center}
h2{font-size:14px;margin:16px 0 6px}p{margin:3px 0}table{border-collapse:collapse;width:100%;margin-top:8px}th,td{border:1px solid #6b7280;padding:4px 7px;text-align:left}
th{background:#f3f4f6}td.n,th.n{text-align:right}.short{color:#b91c1c;font-weight:600}.over{color:#1d4ed8;font-weight:600}.muted{color:#6b7280}
.sign{display:flex;justify-content:space-between;margin-top:44px;text-align:center}.sign>div{width:45%}@page{size:A4;margin:12mm}`

/** Opens a clean printable page; the browser's "Save as PDF" makes the PDF. `body` must already be escaped HTML. */
export function printDocument(title: string, body: string) {
  const w = window.open('', '_blank', 'width=900,height=700')
  if (!w) { toast.error('Trình duyệt đã chặn cửa sổ in. Hãy cho phép cửa sổ bật lên cho trang này rồi bấm lại.'); return }
  w.document.write(`<!doctype html><meta charset="utf-8"><title>${esc(title)}</title><style>${STYLE}</style>${body}`)
  w.document.close()
  w.focus()
  setTimeout(() => w.print(), 250)
}

/** Table rows to a CSV that Excel opens correctly in Vietnamese (UTF-8 with BOM); formulas are neutralised. */
export function downloadCsv(filename: string, rows: (string | number)[][]) {
  const cell = (v: string | number) => { let s = String(v ?? ''); if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`; return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const blob = new Blob(['﻿' + rows.map((r) => r.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
