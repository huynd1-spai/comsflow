// Filter card of "Xử lý hậu mãi": search, category, reason, status, product code, creation date (Vietnam days, end day included)
// and the collapsible bank / assignee / amount range block, as in the V25 page.
import { useEffect, useState } from 'react'
import { FILTER_DEFAULTS, STATUSES, filterProblem, type FilterState, type TicketList } from './returns-tickets-model'
import { Button, Card, Field, SearchInput } from './ui'
import { monthStart, shiftIso, todayIso } from '../lib/format'

const QUICK: [string, string][] = [['1', 'Hôm nay'], ['7', '7 ngày'], ['month', 'Tháng này']]

export function TicketFilters({ value, onChange, options, masked }: { value: FilterState; onChange: (patch: Partial<FilterState>) => void; options?: TicketList['filters']; masked: boolean }) {
  const [text, setText] = useState(value.search)
  // typing waits a moment before it asks the server; a change from outside (clear, link) shows at once
  useEffect(() => setText(value.search), [value.search])
  useEffect(() => {
    if (text === value.search) return
    const t = window.setTimeout(() => onChange({ search: text }), 350)
    return () => window.clearTimeout(t)
  }, [text, value.search, onChange])
  const quick = (key: string) => { const today = todayIso(); onChange({ from: key === 'month' ? monthStart(today) : shiftIso(today, -Number(key) + 1), to: today }) }
  const dirty = (Object.keys(FILTER_DEFAULTS) as (keyof FilterState)[]).some((k) => value[k] !== FILTER_DEFAULTS[k])
  const problem = filterProblem(value)
  const more = !!(value.bank || value.assigned || value.min || value.max)
  const sel = (k: keyof FilterState, label: string, all: string, items: { v: string; l: string }[]) => (
    <Field label={label}><select value={value[k]} onChange={(e) => onChange({ [k]: e.target.value })}><option value="">{all}</option>{items.map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}</select></Field>
  )
  return (
    <Card title="Lọc phiếu hậu mãi" description="Các thẻ phía trên chọn nhanh trạng thái trong phạm vi ngày, lý do, phân loại và các trường đang lọc."
      actions={<Button size="sm" variant="secondary" disabled={!dirty} onClick={() => onChange(FILTER_DEFAULTS)}>Xóa bộ lọc</Button>}>
      <div className="space-y-4">
        <SearchInput value={text} onChange={setText} label="Tìm phiếu hậu mãi" placeholder={masked ? 'Mã phiếu, mã đơn, sản phẩm…' : 'Mã phiếu, mã đơn, khách, sản phẩm, STK…'} />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {sel('category', 'Phân loại', 'Tất cả phân loại', (options?.categories ?? []).map((o) => ({ v: o.id, l: o.name + (o.active ? '' : ' · Ngừng dùng') })))}
          {sel('reason', 'Lý do', 'Tất cả lý do', (options?.reasons ?? []).map((o) => ({ v: o.id, l: o.name + (o.active ? '' : ' · Ngừng dùng') })))}
          <Field label="Trạng thái">
            <select value={value.status} onChange={(e) => onChange({ status: e.target.value })}>
              <option value="">Tất cả trạng thái</option><option value="__open">Các phiếu đang xử lý</option>{STATUSES.map((s) => <option key={s}>{s}</option>)}
            </select>
          </Field>
          {sel('product', 'Mã sản phẩm', 'Tất cả mã sản phẩm', (options?.products ?? []).map((p) => ({ v: p, l: p })))}
          <Field label="Từ ngày tạo"><input type="date" value={value.from} max={value.to || undefined} onChange={(e) => onChange({ from: e.target.value })} /></Field>
          <Field label="Đến ngày tạo"><input type="date" value={value.to} min={value.from || undefined} onChange={(e) => onChange({ to: e.target.value })} /></Field>
        </div>
        <details className="rounded-lg border border-ink-100 px-3 py-2" open={more}>
          <summary className="cursor-pointer text-sm font-medium text-ink-700">Ngân hàng, người phụ trách &amp; khoảng tiền</summary>
          <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {!masked && sel('bank', 'Ngân hàng', 'Tất cả ngân hàng', (options?.banks ?? []).map((b) => ({ v: b, l: b })))}
            {sel('assigned', 'Người phụ trách', 'Tất cả người phụ trách', (options?.assignees ?? []).map((a) => ({ v: a, l: a })))}
            <Field label="Số tiền từ (VND)"><input inputMode="numeric" value={value.min} onChange={(e) => onChange({ min: e.target.value })} placeholder="Không giới hạn" /></Field>
            <Field label="Số tiền đến (VND)"><input inputMode="numeric" value={value.max} onChange={(e) => onChange({ max: e.target.value })} placeholder="Không giới hạn" /></Field>
          </div>
        </details>
        <div className="flex flex-wrap items-center gap-2">
          {QUICK.map(([k, label]) => <Button key={k} type="button" size="sm" variant="secondary" onClick={() => quick(k)}>{label}</Button>)}
          <span className="text-xs text-ink-500">Ngày tạo theo giờ Việt Nam (UTC+7), gồm trọn ngày kết thúc.</span>
        </div>
        {problem && <p role="alert" className="text-sm font-medium text-danger">{problem}</p>}
      </div>
    </Card>
  )
}
