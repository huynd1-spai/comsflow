import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { useState } from 'react'
import { ApiError, del, get, post } from '../lib/api'
import { fmtDate } from '../lib/format'
import { Button, Card, Empty, ErrorBox, Spinner } from './ui'
import { useWarehouses } from './wms-ui'
import { addDays, localToday, mondayOf, type Assignment, type Shift, type Staff } from './wms-model'

const DOW = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN']

/** Weekly grid: rows = active staff, columns = Monday..Sunday; each cell lists the shifts assigned that day. */
export function ScheduleGrid({ staff, shifts, canManage }: { staff: Staff[]; shifts: Shift[]; canManage: boolean }) {
  const qc = useQueryClient()
  const warehouses = useWarehouses()
  const [monday, setMonday] = useState(() => mondayOf(localToday()))
  const [warehouse, setWarehouse] = useState('')
  const days = Array.from({ length: 7 }, (_, i) => addDays(monday, i))
  const today = localToday()
  const sched = useQuery({ queryKey: ['wms', 'schedule', monday], queryFn: () => get<Assignment[]>('/wms/schedule', { date_from: days[0], date_to: days[6] }) })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['wms', 'schedule'] }) }
  const assign = useMutation({ meta: { success: 'Đã phân ca.' },
    mutationFn: (b: { date: string; staff_id: string; shift_id: string }) => post('/wms/schedule', { ...b, warehouse_id: warehouse ? Number(warehouse) : null }),
    onSuccess: refresh,
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh() },
  })
  const unassign = useMutation({ meta: { success: 'Đã bỏ phân ca.' }, mutationFn: (id: string) => del(`/wms/schedule/${id}`), onSuccess: refresh })

  const activeStaff = staff.filter((s) => s.status === 'active')
  const activeShifts = shifts.filter((s) => s.status === 'active')
  const by = new Map<string, Assignment[]>()
  for (const a of sched.data ?? []) by.set(`${a.staff_id}|${a.date}`, [...(by.get(`${a.staff_id}|${a.date}`) ?? []), a])

  return (
    <Card title={`Lịch ca tuần ${fmtDate(days[0])} – ${fmtDate(days[6])}`} actions={(
      <>
        <Button size="sm" variant="secondary" aria-label="Tuần trước" onClick={() => setMonday(addDays(monday, -7))}><ChevronLeft className="h-4 w-4" /></Button>
        <Button size="sm" variant="secondary" onClick={() => setMonday(mondayOf(localToday()))}>Tuần này</Button>
        <Button size="sm" variant="secondary" aria-label="Tuần sau" onClick={() => setMonday(addDays(monday, 7))}><ChevronRight className="h-4 w-4" /></Button>
      </>
    )}>
      {sched.isLoading && <Spinner />}
      <ErrorBox error={sched.error} onRetry={() => sched.refetch()} />
      <ErrorBox error={assign.error ?? unassign.error} />
      {activeStaff.length === 0 || activeShifts.length === 0 ? (
        <Empty>Cần có ít nhất một nhân viên và một ca đang hoạt động để xếp lịch.</Empty>
      ) : (
        <div className="space-y-3">
          {canManage && (
            <label className="field block max-w-xs"><span>Kho gán cho phân ca mới (tùy chọn)</span>
              <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)}>
                <option value="">— Không gán kho —</option>
                {(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            </label>
          )}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[44rem] text-sm">
              <thead>
                <tr className="border-b border-ink-100 bg-ink-50 text-xs text-ink-500">
                  <th className="px-2 py-2 text-left font-medium">Nhân viên</th>
                  {days.map((d, i) => <th key={d} className={`px-2 py-2 text-left font-medium ${d === today ? 'text-brand-700' : ''}`}>{DOW[i]} {d.slice(8, 10)}/{d.slice(5, 7)}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-100">
                {activeStaff.map((s) => (
                  <tr key={s.id}>
                    <th scope="row" className="whitespace-nowrap px-2 py-2 text-left font-medium">{s.name}<div className="text-xs font-normal text-ink-500">{s.code}</div></th>
                    {days.map((d) => {
                      const cell = by.get(`${s.id}|${d}`) ?? []
                      const free = activeShifts.filter((sh) => !cell.some((a) => a.shift_id === sh.id))
                      return (
                        <td key={d} className={`align-top px-2 py-2 ${d === today ? 'bg-brand-50/50' : ''}`}>
                          <div className="flex flex-col gap-1">
                            {cell.map((a) => (
                              <span key={a.id} className="inline-flex items-center justify-between gap-1 rounded-md bg-sky-100 px-2 py-0.5 text-xs font-medium text-sky-800">
                                {a.shift_name}
                                {canManage && <button aria-label={`Bỏ ca ${a.shift_name} của ${s.name} ngày ${fmtDate(d)}`} className="rounded hover:bg-sky-200" onClick={() => unassign.mutate(a.id)}><X className="h-3 w-3" /></button>}
                              </span>
                            ))}
                            {canManage && free.length > 0 && (
                              <select aria-label={`Thêm ca cho ${s.name} ngày ${fmtDate(d)}`} className="!pl-2 !py-0.5 !text-xs" value=""
                                onChange={(e) => e.target.value && assign.mutate({ date: d, staff_id: s.id, shift_id: e.target.value })}>
                                <option value="">+ ca</option>
                                {free.map((sh) => <option key={sh.id} value={sh.id}>{sh.name}</option>)}
                              </select>
                            )}
                            {!canManage && cell.length === 0 && <span className="text-ink-500">—</span>}
                          </div>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-ink-500">Khi nhân viên (đã gắn tài khoản) quét, ca được ghi theo phân ca của ngày hôm đó; nếu có nhiều ca, hệ thống chọn ca đang diễn ra.</p>
        </div>
      )}
    </Card>
  )
}
