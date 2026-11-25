import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Pencil, Plus, Trash2, Undo2 } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Badge, Button, Card, ChannelBadge, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { ExpenseFormModal } from '../../components/expenses-form'
import {
  BASIS_LABEL, CHANNEL_KEYS, netAmount, sharesText, statusBody,
  type Expense, type ExpenseKind, type ExpenseStatus, type OverviewAlloc,
} from '../../components/expenses-model'
import { usePeriod } from '../../context/PeriodContext'
import { del, get, put } from '../../lib/api'
import { fmtDate, fmtNum, fmtVnd } from '../../lib/format'

export default function ExpensesPage() {
  const { from, to } = usePeriod()
  const qc = useQueryClient()
  const [kind, setKind] = useState<'' | ExpenseKind>('')
  const [status, setStatus] = useState<'' | ExpenseStatus>('')
  const [form, setForm] = useState<{ expense: Expense | null; kind: ExpenseKind } | null>(null)
  const [confirmDel, setConfirmDel] = useState<Expense | null>(null)
  const [flash, setFlash] = useState('')

  const list = useQuery({ queryKey: ['expenses', 'list'], queryFn: () => get<Expense[]>('/expenses') })
  const alloc = useQuery({ queryKey: ['overview', 'expense-allocation', from, to], queryFn: () => get<OverviewAlloc>('/pnl/overview', { date_from: from, date_to: to }) })

  const refresh = () => { for (const k of ['expenses', 'overview', 'pnl', 'alerts', 'reports']) void qc.invalidateQueries({ queryKey: [k] }) }

  const toggle = useMutation({
    mutationFn: ({ e, next }: { e: Expense; next: ExpenseStatus }) => put<Expense>(`/expenses/${e.id}`, statusBody(e, next)),
    onSuccess: (e) => { setFlash(e.status === 'approved' ? `Đã duyệt "${e.name}": khoản chi được trừ vào P&L.` : `Đã bỏ duyệt "${e.name}": khoản chi không còn trừ vào P&L.`); refresh() },
    onError: () => refresh(), // most likely a 409: show the fresh list
  })
  const remove = useMutation({
    mutationFn: (e: Expense) => del(`/expenses/${e.id}`),
    onSuccess: (_r, e) => { setConfirmDel(null); setFlash(`Đã xóa "${e.name}".`); refresh() },
  })

  const rows = (list.data ?? []).filter((e) => (!kind || e.kind === kind) && (!status || e.status === status))
  const a = alloc.data?.expense_allocation

  return (
    <>
      <PageHeader
        title="Chi phí"
        subtitle="Chi phí bổ sung ngoài P&L gốc: định phí và biến phí, phân bổ theo kênh và kỳ."
        actions={<><Button variant="secondary" onClick={() => setForm({ expense: null, kind: 'variable' })}><Plus className="h-4 w-4" />Thêm biến phí</Button><Button onClick={() => setForm({ expense: null, kind: 'fixed' })}><Plus className="h-4 w-4" />Thêm định phí</Button></>}
      />

      <div className="space-y-5">
        <Notice tone="warning">
          Chỉ khoản chi <strong>Đã duyệt</strong> mới bị trừ khỏi lợi nhuận trên P&L. Khoản Nháp chỉ để theo dõi. ADS, phí sàn, TSP và giá vốn đã nằm sẵn trong P&L gốc nên <strong>không nhập lại ở đây</strong>, tránh trừ hai lần.
        </Notice>
        {flash && <Notice tone="success">{flash}</Notice>}
        <ErrorBox error={toggle.error} />

        <Card
          title="Danh sách khoản chi" padded={false}
          actions={(
            <div className="flex flex-wrap gap-2">
              <select aria-label="Lọc theo loại" className="!w-auto" value={kind} onChange={(e) => setKind(e.target.value as '' | ExpenseKind)}>
                <option value="">Mọi loại</option><option value="fixed">Định phí</option><option value="variable">Biến phí</option>
              </select>
              <select aria-label="Lọc theo trạng thái" className="!w-auto" value={status} onChange={(e) => setStatus(e.target.value as '' | ExpenseStatus)}>
                <option value="">Mọi trạng thái</option><option value="draft">Nháp</option><option value="approved">Đã duyệt</option>
              </select>
            </div>
          )}
        >
          <div className="p-4">
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {list.data && rows.length === 0 && <Empty>{list.data.length ? 'Không có khoản chi nào khớp bộ lọc.' : 'Chưa có khoản chi bổ sung nào. Bấm "Thêm định phí" hoặc "Thêm biến phí".'}</Empty>}
            {rows.length > 0 && (
              <Table head={[{ label: 'Khoản chi' }, { label: 'Loại' }, { label: 'Kỳ / cách tính' }, { label: 'Số tiền', right: true }, { label: 'Kênh' }, { label: 'Trạng thái' }, { label: 'Thao tác', right: true }]}>
                {rows.map((e) => {
                  const counted = netAmount(e.amount, e.vat_rate, e.vat_included, e.deduct_vat)
                  return (
                    <tr key={e.id}>
                      <Td>
                        <div className="font-medium">{e.name}</div>
                        {(e.category || e.budget_purpose) && <div className="text-xs text-ink-500">{[e.category, e.budget_purpose].filter(Boolean).join(' · ')}</div>}
                      </Td>
                      <Td><Badge tone={e.kind === 'fixed' ? 'blue' : 'brand'}>{e.kind === 'fixed' ? 'Định phí' : 'Biến phí'}</Badge></Td>
                      <Td className="text-xs text-ink-700">
                        {e.kind === 'fixed'
                          ? <><div className="whitespace-nowrap">{fmtDate(e.period_start)}{e.period_end ? ` – ${fmtDate(e.period_end)}` : ''}</div><div className="text-ink-500">{BASIS_LABEL[e.allocation_basis]}</div></>
                          : e.driver === 'revenue' ? `${e.rate_percent}% doanh thu / GMV` : `${fmtNum(e.unit_amount)} ₫ mỗi đơn`}
                      </Td>
                      <Td right>
                        {e.kind === 'fixed' ? <><div>{fmtNum(e.amount)}</div>{counted !== e.amount && <div className="text-xs text-ink-500">vào P&L {fmtNum(counted)}</div>}</> : <span className="text-ink-500">—</span>}
                      </Td>
                      <Td className="text-xs text-ink-700">{sharesText(e)}</Td>
                      <Td><Badge tone={e.status === 'approved' ? 'green' : 'amber'}>{e.status === 'approved' ? 'Đã duyệt' : 'Nháp'}</Badge></Td>
                      <Td right>
                        <div className="flex justify-end gap-1">
                          {e.status === 'draft'
                            ? <Button size="sm" variant="ghost" loading={toggle.isPending && toggle.variables?.e.id === e.id} aria-label={`Duyệt ${e.name}`} onClick={() => { setFlash(''); toggle.mutate({ e, next: 'approved' }) }}><CheckCircle2 className="h-4 w-4 text-emerald-600" /><span className="hidden xl:inline">Duyệt</span></Button>
                            : <Button size="sm" variant="ghost" loading={toggle.isPending && toggle.variables?.e.id === e.id} aria-label={`Bỏ duyệt ${e.name}`} onClick={() => { setFlash(''); toggle.mutate({ e, next: 'draft' }) }}><Undo2 className="h-4 w-4" /><span className="hidden xl:inline">Bỏ duyệt</span></Button>}
                          <Button size="sm" variant="ghost" aria-label={`Sửa ${e.name}`} onClick={() => setForm({ expense: e, kind: e.kind })}><Pencil className="h-4 w-4" /><span className="hidden xl:inline">Sửa</span></Button>
                          <Button size="sm" variant="ghost" aria-label={`Xóa ${e.name}`} onClick={() => { remove.reset(); setConfirmDel(e) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                        </div>
                      </Td>
                    </tr>
                  )
                })}
              </Table>
            )}
          </div>
        </Card>

        <Card title={`Phân bổ trong kỳ ${fmtDate(from)} – ${fmtDate(to)}`}>
          <p className="mb-3 text-xs text-ink-500">Chỉ gồm khoản Đã duyệt. Đây là số bị trừ khỏi lợi nhuận của từng kênh trong kỳ đang chọn.</p>
          {alloc.isLoading && <Spinner />}
          <ErrorBox error={alloc.error} onRetry={() => alloc.refetch()} />
          {a && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {CHANNEL_KEYS.map((c) => (
                  <div key={c} className="rounded-lg border border-ink-100 p-3"><ChannelBadge channel={c} /><div className="num mt-1 text-lg font-bold">{fmtVnd(a.by_channel[c] ?? 0)}</div></div>
                ))}
                <div className="rounded-lg border border-ink-100 bg-ink-50 p-3"><span className="text-xs font-medium text-ink-500">Tổng phân bổ</span><div className="num mt-1 text-lg font-bold">{fmtVnd(a.total)}</div></div>
              </div>

              {a.unmatched.length > 0 && (
                <Notice tone="warning">
                  <p className="font-medium">Có khoản chưa phân bổ đủ trong kỳ:</p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-5">
                    {a.unmatched.map((u, i) => (
                      <li key={`${u.expense_id}-${i}`}>
                        <strong>{u.name}</strong>{u.channel ? ` (${u.channel === 'tiktok' ? 'TikTok' : u.channel === 'shopee' ? 'Shopee' : 'Bán lẻ'})` : ''}: {u.reason ?? 'thiếu căn cứ phân bổ'}
                        {u.amount ? ` — khoảng ${fmtNum(u.amount)} ₫ chưa được trừ` : ''}{u.partial ? ' (một phần)' : ''}
                      </li>
                    ))}
                  </ul>
                </Notice>
              )}

              {a.lines.length === 0 && a.unmatched.length === 0 && <Empty>Không có khoản chi đã duyệt nào rơi vào kỳ này.</Empty>}
              {a.lines.length > 0 && (
                <Table head={[{ label: 'Khoản chi' }, { label: 'Kênh' }, { label: 'Loại' }, { label: 'Số tiền', right: true }]}>
                  {a.lines.map((l, i) => (
                    <Fragment key={`${l.expense_id}-${l.channel}-${i}`}>
                      <tr>
                        <Td className="font-medium">{l.name}</Td><Td><ChannelBadge channel={l.channel} /></Td>
                        <Td className="text-xs text-ink-700">{l.kind === 'fixed' ? 'Định phí' : l.kind === 'variable-revenue' ? 'Biến phí theo doanh thu' : 'Biến phí theo đơn'}{l.orders != null ? ` (${fmtNum(l.orders)} đơn)` : ''}</Td>
                        <Td right>{fmtNum(l.amount)}</Td>
                      </tr>
                      {l.audit && l.audit.length > 0 && (
                        <tr>
                          <td colSpan={4} className="bg-ink-50 px-3 py-2">
                            <details>
                              <summary className="cursor-pointer text-xs font-medium text-ink-700">Chi tiết theo ngày ({l.audit.length} ngày)</summary>
                              <Table className="mt-2" head={[{ label: 'Ngày' }, { label: 'Căn cứ (GMV)', right: true }, { label: 'Tỷ lệ %', right: true }, { label: 'Phí', right: true }, { label: 'VAT tách', right: true }, { label: 'Vào P&L', right: true }]}>
                                {l.audit.map((r) => (
                                  <tr key={r.date}><Td>{fmtDate(r.date)}</Td><Td right>{fmtNum(r.base)}</Td><Td right>{r.rate_percent}</Td><Td right>{fmtNum(r.fee)}</Td><Td right>{fmtNum(r.vat_removed)}</Td><Td right>{fmtNum(r.amount)}</Td></tr>
                                ))}
                              </Table>
                            </details>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </Table>
              )}
            </div>
          )}
        </Card>
      </div>

      {form && (
        <ExpenseFormModal
          expense={form.expense} defaultKind={form.kind} onClose={() => setForm(null)}
          onSaved={(e) => { setForm(null); setFlash(`Đã lưu "${e.name}" (${e.status === 'approved' ? 'Đã duyệt, đang trừ vào P&L' : 'Nháp, chưa trừ vào P&L'}).`); refresh() }}
        />
      )}

      <Modal
        open={!!confirmDel} title="Xóa khoản chi" onClose={() => setConfirmDel(null)}
        footer={<><Button variant="ghost" onClick={() => setConfirmDel(null)}>Giữ lại</Button><Button variant="danger" loading={remove.isPending} onClick={() => confirmDel && remove.mutate(confirmDel)}>Xóa</Button></>}
      >
        <div className="space-y-3 text-sm">
          <p>Xóa vĩnh viễn khoản chi <strong>{confirmDel?.name}</strong>?{confirmDel?.status === 'approved' ? ' Khoản này đang được trừ vào P&L; sau khi xóa, lợi nhuận sẽ tăng tương ứng.' : ''} Nếu chỉ muốn tạm ngưng, hãy dùng "Bỏ duyệt".</p>
          <ErrorBox error={remove.error} />
        </div>
      </Modal>
    </>
  )
}
