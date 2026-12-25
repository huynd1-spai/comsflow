import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Plus, Trash2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, ChannelBadge, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Stat, Table, Td, problemOf } from '../../components/ui'
import { usePeriod } from '../../context/PeriodContext'
import { del, get, post } from '../../lib/api'
import { fmtDate, fmtNum, fmtPct, fmtVnd, profitClass, todayIso } from '../../lib/format'
import { useKept } from '../../lib/kept'

type Tab = 'cash' | 'budget' | 'goal'
const TABS: { id: Tab; label: string }[] = [{ id: 'cash', label: 'Sổ thu chi' }, { id: 'budget', label: 'Ngân sách' }, { id: 'goal', label: 'Mục tiêu' }]
const CHANNEL_OPTS = [['all', 'Tất cả kênh'], ['tiktok', 'TikTok Shop'], ['shopee', 'Shopee'], ['retail', 'Bán lẻ']] as const
const thisMonth = () => todayIso().slice(0, 7)

function ChannelSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <select value={value} onChange={(e) => onChange(e.target.value)}>{CHANNEL_OPTS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
}

function ConfirmDelete({ open, what, loading, error, onCancel, onConfirm }: { open: boolean; what: ReactNode; loading: boolean; error: unknown; onCancel: () => void; onConfirm: () => void }) {
  return (
    <Modal open={open} onClose={onCancel} title="Xác nhận xóa" footer={<><Button variant="ghost" onClick={onCancel}>Hủy</Button><Button variant="danger" loading={loading} onClick={onConfirm}>Xóa</Button></>}>
      <div className="space-y-2 text-sm"><p>Xóa {what}? Hành động này không hoàn tác được.</p><ErrorBox error={error} /></div>
    </Modal>
  )
}

const numOk = (s: string) => s.trim() !== '' && !Number.isNaN(Number(s))

// ------------------------------------------------------------------ cash book

interface CashEntry { id: string; date: string; direction: 'in' | 'out'; amount: number; category: string; description: string; channel: string }
interface CashList { entries: CashEntry[]; total_in: number; total_out: number; net: number }

function CashTab() {
  const qc = useQueryClient()
  const { from, to } = usePeriod()
  const q = useQuery({ queryKey: ['cashbook', 'entries', from, to], queryFn: () => get<CashList>('/cashbook', { date_from: from, date_to: to }) })
  const [f, setF] = useState({ date: todayIso(), direction: 'in', amount: '', category: '', description: '', channel: 'all' })
  const [touched, setTouched] = useState(false)
  const [toDelete, setToDelete] = useState<CashEntry | null>(null)
  const set = (k: keyof typeof f, v: string) => setF((p) => ({ ...p, [k]: v }))
  const errs: string[] = []
  if (!f.date) errs.push('Chọn ngày.')
  if (!numOk(f.amount) || Number(f.amount) <= 0 || !Number.isInteger(Number(f.amount))) errs.push('Số tiền phải là số nguyên dương (₫).')

  const add = useMutation({ meta: { success: 'Đã thêm giao dịch.' },
    mutationFn: () => post('/cashbook', { ...f, amount: Number(f.amount), category: f.category.trim(), description: f.description.trim() }),
    onSuccess: () => { setF((p) => ({ ...p, amount: '', category: '', description: '' })); setTouched(false); void qc.invalidateQueries({ queryKey: ['cashbook'] }) },
  })
  const remove = useMutation({ meta: { success: 'Đã xóa giao dịch.' },
    mutationFn: (c: CashEntry) => del(`/cashbook/${c.id}`),
    onSuccess: () => { setToDelete(null); void qc.invalidateQueries({ queryKey: ['cashbook'] }) },
  })
  const d = q.data

  return (
    <div className="space-y-5">
      <Notice tone="info">
        Sổ thu chi là sổ nhập tay: đơn bán lẻ, chi phí và P&amp;L <b>không tự tạo phiếu thu/chi</b>. Số “đã thanh toán” (paid_amount) trên đơn bán lẻ chỉ là thông tin tham khảo, không phải bút toán sổ quỹ. Muốn ghi nhận tiền thực thu/chi, hãy thêm phiếu ở đây.
      </Notice>
      <Card title="Thêm phiếu thu / chi">
        <form className="space-y-3" noValidate onSubmit={(e) => { e.preventDefault(); setTouched(true); if (!errs.length) add.mutate() }}>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Field error={touched ? problemOf(errs, 'Chọn ngày') : undefined} label="Ngày"><input type="date" value={f.date} onChange={(e) => set('date', e.target.value)} required /></Field>
            <Field label="Loại phiếu"><select value={f.direction} onChange={(e) => set('direction', e.target.value)}><option value="in">Thu (tiền vào)</option><option value="out">Chi (tiền ra)</option></select></Field>
            <Field error={touched ? problemOf(errs, 'Số tiền') : undefined} label="Số tiền (₫)"><input type="number" min={1} step={1} inputMode="numeric" value={f.amount} onChange={(e) => set('amount', e.target.value)} required /></Field>
            <Field label="Danh mục"><input value={f.category} onChange={(e) => set('category', e.target.value)} placeholder="Ví dụ: Rút tiền sàn, Nhập vải…" /></Field>
            <Field label="Kênh"><ChannelSelect value={f.channel} onChange={(v) => set('channel', v)} /></Field>
            <Field label="Diễn giải"><input value={f.description} onChange={(e) => set('description', e.target.value)} /></Field>
          </div>
          {touched && errs.length > 0 && <Notice tone="danger"><ul className="list-disc pl-4">{errs.map((x) => <li key={x}>{x}</li>)}</ul></Notice>}
          <ErrorBox error={add.error} />
          <Button type="submit" loading={add.isPending}><Plus className="h-4 w-4" />Thêm phiếu</Button>
        </form>
      </Card>

      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {d && (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Tổng thu" value={fmtVnd(d.total_in)} />
            <Stat label="Tổng chi" value={fmtVnd(d.total_out)} />
            <Stat label="Chênh lệch thu − chi" value={fmtVnd(d.net)} tone={d.net >= 0 ? 'good' : 'bad'} />
          </div>
          <Card title={`Phiếu trong kỳ ${fmtDate(from)} → ${fmtDate(to)}`} padded={false}>
            {d.entries.length === 0 ? <div className="p-4"><Empty>Chưa có phiếu thu/chi trong kỳ này.</Empty></div> : (
              <Table paginate unit="giao dịch" head={[{ label: 'Ngày' }, { label: 'Loại' }, { label: 'Kênh' }, { label: 'Danh mục' }, { label: 'Diễn giải' }, { label: 'Số tiền', right: true }, { label: '' }]}>
                {d.entries.map((c) => (
                  <tr key={c.id}>
                    <Td className="whitespace-nowrap">{fmtDate(c.date)}</Td>
                    <Td>{c.direction === 'in' ? <Badge tone="green">Thu</Badge> : <Badge tone="red">Chi</Badge>}</Td>
                    <Td><ChannelBadge channel={c.channel} /></Td><Td>{c.category || '—'}</Td><Td className="max-w-[18rem] break-words">{c.description}</Td>
                    <Td right className={c.direction === 'in' ? 'text-emerald-600' : 'text-rose-600'}>{c.direction === 'in' ? '+' : '−'}{fmtNum(c.amount)}</Td>
                    <Td><Button size="sm" variant="ghost" aria-label="Xóa phiếu" onClick={() => { setToDelete(c); remove.reset() }}><Trash2 className="h-4 w-4 text-rose-600" /></Button></Td>
                  </tr>
                ))}
              </Table>
            )}
            {d.entries.length >= 1000 && <p className="px-4 pb-3 text-xs text-ink-500">Chỉ hiển thị 1.000 phiếu mới nhất; tổng thu/chi tính trên các phiếu này.</p>}
          </Card>
        </>
      )}
      <ConfirmDelete open={!!toDelete} what={toDelete && <>phiếu {toDelete.direction === 'in' ? 'thu' : 'chi'} <b>{fmtVnd(toDelete.amount)}</b> ngày {fmtDate(toDelete.date)}</>}
        loading={remove.isPending} error={remove.error} onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)} />
    </div>
  )
}

// ------------------------------------------------------------------ budgets

interface Budget { id: number; month: string; category: string; channel: string; amount: number }

function BudgetTab() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['cashbook', 'budgets'], queryFn: () => get<Budget[]>('/budgets') })
  const [f, setF] = useState({ month: thisMonth(), category: '', channel: 'all', amount: '' })
  const [touched, setTouched] = useState(false)
  const [toDelete, setToDelete] = useState<Budget | null>(null)
  const set = (k: keyof typeof f, v: string) => setF((p) => ({ ...p, [k]: v }))
  const errs: string[] = []
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(f.month)) errs.push('Chọn tháng.')
  if (!f.category.trim()) errs.push('Nhập danh mục ngân sách.')
  if (!numOk(f.amount) || Number(f.amount) < 0 || !Number.isInteger(Number(f.amount))) errs.push('Số tiền phải là số nguyên không âm (₫).')
  const done = () => { void qc.invalidateQueries({ queryKey: ['cashbook'] }); void qc.invalidateQueries({ queryKey: ['alerts'] }) }
  const add = useMutation({ meta: { success: 'Đã thêm dòng ngân sách.' },
    mutationFn: () => post('/budgets', { month: f.month, category: f.category.trim(), channel: f.channel, amount: Number(f.amount) }),
    onSuccess: () => { setF((p) => ({ ...p, category: '', amount: '' })); setTouched(false); done() },
  })
  const remove = useMutation({ meta: { success: 'Đã xóa dòng ngân sách.' }, mutationFn: (b: Budget) => del(`/budgets/${b.id}`), onSuccess: () => { setToDelete(null); done() } })

  return (
    <div className="space-y-5">
      <Notice tone="info">Ngân sách được đối chiếu với các khoản chi đã duyệt cùng danh mục trong tháng; vượt ngân sách sẽ hiện ở trang <Link className="font-medium underline" to="/finance/alerts">Cảnh báo</Link>.</Notice>
      <Card title="Thêm ngân sách tháng">
        <form className="space-y-3" noValidate onSubmit={(e) => { e.preventDefault(); setTouched(true); if (!errs.length) add.mutate() }}>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field error={touched ? problemOf(errs, 'Chọn tháng') : undefined} label="Tháng"><input type="month" value={f.month} onChange={(e) => set('month', e.target.value)} required /></Field>
            <Field error={touched ? problemOf(errs, 'danh mục ngân sách') : undefined} label="Danh mục"><input value={f.category} onChange={(e) => set('category', e.target.value)} maxLength={100} required /></Field>
            <Field label="Kênh"><ChannelSelect value={f.channel} onChange={(v) => set('channel', v)} /></Field>
            <Field error={touched ? problemOf(errs, 'Số tiền') : undefined} label="Ngân sách (₫)"><input type="number" min={0} step={1} inputMode="numeric" value={f.amount} onChange={(e) => set('amount', e.target.value)} required /></Field>
          </div>
          {touched && errs.length > 0 && <Notice tone="danger"><ul className="list-disc pl-4">{errs.map((x) => <li key={x}>{x}</li>)}</ul></Notice>}
          <ErrorBox error={add.error} />
          <Button type="submit" loading={add.isPending}><Plus className="h-4 w-4" />Thêm ngân sách</Button>
        </form>
      </Card>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data && (q.data.length === 0 ? <Empty>Chưa có ngân sách nào.</Empty> : (
        <Card padded={false}>
          <Table paginate unit="dòng" pageParam="bpage" head={[{ label: 'Tháng' }, { label: 'Danh mục' }, { label: 'Kênh' }, { label: 'Ngân sách', right: true }, { label: '' }]}>
            {q.data.map((b) => (
              <tr key={b.id}><Td>{b.month.slice(5)}/{b.month.slice(0, 4)}</Td><Td>{b.category}</Td><Td><ChannelBadge channel={b.channel} /></Td><Td right>{fmtNum(b.amount)}</Td>
                <Td><Button size="sm" variant="ghost" aria-label={`Xóa ngân sách ${b.category}`} onClick={() => { setToDelete(b); remove.reset() }}><Trash2 className="h-4 w-4 text-rose-600" /></Button></Td></tr>
            ))}
          </Table>
        </Card>
      ))}
      <ConfirmDelete open={!!toDelete} what={toDelete && <>ngân sách <b>{toDelete.category}</b> tháng {toDelete.month}</>} loading={remove.isPending} error={remove.error}
        onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)} />
    </div>
  )
}

// ------------------------------------------------------------------ goals

interface Goal { id: number; month: string; metric: 'revenue' | 'profit'; channel: string; target: number; source: 'live' | 'manual'; actual: number | null; progress: number }

function GoalTab() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['cashbook', 'goals'], queryFn: () => get<Goal[]>('/goals') })
  const [f, setF] = useState({ month: thisMonth(), metric: 'revenue', channel: 'all', target: '', source: 'live', manual_value: '' })
  const [touched, setTouched] = useState(false)
  const [toDelete, setToDelete] = useState<Goal | null>(null)
  const set = (k: keyof typeof f, v: string) => setF((p) => ({ ...p, [k]: v }))
  const errs: string[] = []
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(f.month)) errs.push('Chọn tháng.')
  if (!numOk(f.target) || Number(f.target) <= 0) errs.push('Mục tiêu phải lớn hơn 0.')
  if (f.source === 'manual' && !numOk(f.manual_value)) errs.push('Nhập giá trị thực tế khi chọn nguồn nhập tay.')
  const done = () => { void qc.invalidateQueries({ queryKey: ['cashbook'] }); void qc.invalidateQueries({ queryKey: ['alerts'] }) }
  const add = useMutation({ meta: { success: 'Đã thêm mục tiêu.' },
    mutationFn: () => post('/goals', { month: f.month, metric: f.metric, channel: f.channel, target: Number(f.target), source: f.source, manual_value: f.source === 'manual' ? Number(f.manual_value) : null }),
    onSuccess: () => { setF((p) => ({ ...p, target: '', manual_value: '' })); setTouched(false); done() },
  })
  const remove = useMutation({ meta: { success: 'Đã xóa mục tiêu.' }, mutationFn: (g: Goal) => del(`/goals/${g.id}`), onSuccess: () => { setToDelete(null); done() } })

  return (
    <div className="space-y-5">
      <Notice tone="info">Nguồn “Tính trực tiếp” lấy doanh thu/lợi nhuận từ P&amp;L trong tháng (là số tạm tính nếu dữ liệu chưa đủ). Nguồn “Nhập tay” dùng giá trị bạn tự nhập.</Notice>
      <Card title="Thêm mục tiêu tháng">
        <form className="space-y-3" noValidate onSubmit={(e) => { e.preventDefault(); setTouched(true); if (!errs.length) add.mutate() }}>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Field error={touched ? problemOf(errs, 'Chọn tháng') : undefined} label="Tháng"><input type="month" value={f.month} onChange={(e) => set('month', e.target.value)} required /></Field>
            <Field label="Chỉ tiêu"><select value={f.metric} onChange={(e) => set('metric', e.target.value)}><option value="revenue">Doanh thu</option><option value="profit">Lợi nhuận</option></select></Field>
            <Field label="Kênh"><ChannelSelect value={f.channel} onChange={(v) => set('channel', v)} /></Field>
            <Field error={touched ? problemOf(errs, 'Mục tiêu phải') : undefined} label="Mục tiêu (₫)"><input type="number" min={1} step="any" inputMode="decimal" value={f.target} onChange={(e) => set('target', e.target.value)} required /></Field>
            <Field label="Nguồn số thực tế"><select value={f.source} onChange={(e) => set('source', e.target.value)}><option value="live">Tính trực tiếp từ P&amp;L</option><option value="manual">Nhập tay</option></select></Field>
            {f.source === 'manual' && <Field error={touched ? problemOf(errs, 'giá trị thực tế') : undefined} label="Giá trị thực tế (₫)"><input type="number" step="any" inputMode="decimal" value={f.manual_value} onChange={(e) => set('manual_value', e.target.value)} required /></Field>}
          </div>
          {touched && errs.length > 0 && <Notice tone="danger"><ul className="list-disc pl-4">{errs.map((x) => <li key={x}>{x}</li>)}</ul></Notice>}
          <ErrorBox error={add.error} />
          <Button type="submit" loading={add.isPending}><Plus className="h-4 w-4" />Thêm mục tiêu</Button>
        </form>
      </Card>
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data && (q.data.length === 0 ? <Empty>Chưa có mục tiêu nào.</Empty> : (
        <div className="grid gap-4 md:grid-cols-2">
          {q.data.map((g) => {
            const pct = Math.max(0, Math.min(1, g.progress))
            return (
              <div key={g.id} className="rounded-xl border border-ink-100 bg-white p-4 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 text-sm font-medium">{g.metric === 'revenue' ? 'Doanh thu' : 'Lợi nhuận'} tháng {g.month.slice(5)}/{g.month.slice(0, 4)} <ChannelBadge channel={g.channel} /><Badge tone={g.source === 'live' ? 'brand' : 'gray'}>{g.source === 'live' ? 'Trực tiếp' : 'Nhập tay'}</Badge></div>
                  <Button size="sm" variant="ghost" aria-label="Xóa mục tiêu" onClick={() => { setToDelete(g); remove.reset() }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                </div>
                <div className="mt-2 flex items-baseline justify-between text-sm"><span className={clsx('num font-semibold', g.actual != null && profitClass(g.actual))}>{fmtVnd(g.actual)}</span><span className="num text-ink-500">/ {fmtVnd(g.target)}</span></div>
                <div className="mt-1 h-2.5 overflow-hidden rounded-full bg-ink-100" role="progressbar" aria-valuenow={Math.round(g.progress * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="Tiến độ mục tiêu">
                  <div className={clsx('h-full', g.progress >= 1 ? 'bg-emerald-500' : 'bg-brand-500')} style={{ width: `${pct * 100}%` }} />
                </div>
                <div className="mt-1 text-xs text-ink-500">Đạt {fmtPct(g.progress)} mục tiêu{g.progress >= 1 ? ' (hoàn thành)' : ''}</div>
              </div>
            )
          })}
        </div>
      ))}
      <ConfirmDelete open={!!toDelete} what={toDelete && <>mục tiêu {toDelete.metric === 'revenue' ? 'doanh thu' : 'lợi nhuận'} tháng {toDelete.month}</>} loading={remove.isPending} error={remove.error}
        onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)} />
    </div>
  )
}

export default function Cashbook() {
  const [tab, setTab] = useKept<Tab>('Cashbook.tab', 'cash')
  return (
    <>
      <PageHeader title="Dòng tiền & kế hoạch" subtitle="Sổ thu chi nhập tay, ngân sách và mục tiêu theo tháng." />
      <div role="tablist" aria-label="Dòng tiền và kế hoạch" className="mb-5 flex gap-1 overflow-x-auto border-b border-ink-100">
        {TABS.map((t) => (
          <button key={t.id} role="tab" id={`tab-${t.id}`} aria-selected={tab === t.id} aria-controls={`panel-${t.id}`} onClick={() => setTab(t.id)}
            className={clsx('-mb-px whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium', tab === t.id ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800')}>{t.label}</button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === 'cash' && <CashTab />}
        {tab === 'budget' && <BudgetTab />}
        {tab === 'goal' && <GoalTab />}
      </div>
    </>
  )
}
