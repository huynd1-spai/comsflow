import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MapPin, Pencil, Plus, Trash2, Warehouse as WarehouseIcon } from 'lucide-react'
import { useId, useState, type FormEvent } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, toastResult, problemOf } from '../../components/ui'
import { CODE_HINT, CODE_RE, normCode, rowKey, type MasterStatus, type WarehouseDto } from '../../components/master-model'
import { ConfirmDialog, InUseHint, ReadOnlyNotice, StatusBadge, StatusSelect, useMasterWrite } from '../../components/master-ui'
import { del, get, post, put } from '../../lib/api'

interface LocRow { key: string; code: string; name: string; note: string }
interface FormState { code: string; name: string; address: string; status: MasterStatus; note: string; locations: LocRow[] }

function WarehouseFormModal({ wh, onClose, onSaved }: { wh: WarehouseDto | null; onClose: () => void; onSaved: (w: WarehouseDto) => void }) {
  const [f, setF] = useState<FormState>(() => wh
    ? { code: wh.code, name: wh.name, address: wh.address, status: wh.status, note: wh.note, locations: wh.locations.map((l) => ({ key: rowKey(), code: l.code, name: l.name, note: l.note })) }
    : { code: '', name: '', address: '', status: 'active', note: '', locations: [] })
  const [problems, setProblems] = useState<string[]>([])
  const formId = useId()
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }))
  const setLoc = (key: string, patch: Partial<LocRow>) => setF((s) => ({ ...s, locations: s.locations.map((l) => (l.key === key ? { ...l, ...patch } : l)) }))

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        code: f.code.trim(), name: f.name.trim(), address: f.address.trim(), status: f.status, note: f.note.trim(),
        locations: f.locations.map((l) => ({ code: l.code.trim(), name: l.name.trim(), note: l.note.trim() })),
      }
      if (!wh) return post<WarehouseDto>('/master/warehouses', body)
      return put<WarehouseDto>(`/master/warehouses/${wh.id}`, body)
    },
    onSuccess: onSaved,
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    const errs: string[] = []
    if (!CODE_RE.test(f.code.trim())) errs.push('Mã kho không hợp lệ. ' + CODE_HINT)
    if (!f.name.trim()) errs.push('Tên kho là bắt buộc.')
    const seen = new Set<string>()
    f.locations.forEach((l, i) => {
      const c = l.code.trim().toUpperCase()
      if (!CODE_RE.test(c)) errs.push(`Vị trí dòng ${i + 1}: mã không hợp lệ. ${CODE_HINT}`)
      else if (seen.has(c)) errs.push(`Mã vị trí "${c}" bị lặp trong cùng kho.`)
      seen.add(c)
    })
    setProblems(errs)
    if (!errs.length) save.mutate()
  }

  return (
    <Modal
      open wide title={wh ? `Sửa kho: ${wh.code}` : 'Thêm kho'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={formId} loading={save.isPending}>{wh ? 'Lưu thay đổi' : 'Tạo kho'}</Button></>)}
    >
      <form id={formId} onSubmit={submit} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field error={problemOf(problems, 'Mã kho không')} label="Mã kho *" hint={CODE_HINT}><input value={f.code} onChange={(e) => set('code', normCode(e.target.value))} maxLength={60} required autoFocus autoComplete="off" /></Field>
          <Field error={problemOf(problems, 'Tên kho')} label="Tên kho *"><input value={f.name} onChange={(e) => set('name', e.target.value)} maxLength={200} required /></Field>
          <Field label="Địa chỉ" className="sm:col-span-2"><input value={f.address} onChange={(e) => set('address', e.target.value)} maxLength={400} /></Field>
          <StatusSelect value={f.status} onChange={(v) => set('status', v)} />
          <Field label="Ghi chú"><input value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        </div>

        <div>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-ink-800">Vị trí trong kho ({f.locations.length})</h4>
            <Button type="button" size="sm" variant="secondary" onClick={() => setF((s) => ({ ...s, locations: [...s.locations, { key: rowKey(), code: '', name: '', note: '' }] }))}><Plus className="h-4 w-4" />Thêm vị trí</Button>
          </div>
          {f.locations.length === 0 && <p className="rounded-lg border border-dashed border-ink-300 p-4 text-center text-xs text-ink-500">Chưa có vị trí. Thêm kệ, khu hoặc ô hàng (VD: A1, KHU-HOAN).</p>}
          <div className="space-y-2">
            {f.locations.map((l, i) => (
              <div key={l.key} className="grid grid-cols-1 gap-2 rounded-lg border border-ink-100 p-2 sm:grid-cols-[1fr_1.4fr_1.4fr_auto] sm:items-end">
                <Field error={problemOf(problems, `Vị trí dòng ${i + 1}:`) ?? (l.code.trim() ? problemOf(problems, `"${l.code.trim().toUpperCase()}" bị lặp`) : undefined)} label="Mã vị trí *"><input value={l.code} onChange={(e) => setLoc(l.key, { code: normCode(e.target.value) })} maxLength={60} autoComplete="off" aria-label={`Mã vị trí dòng ${i + 1}`} /></Field>
                <Field label="Tên"><input value={l.name} onChange={(e) => setLoc(l.key, { name: e.target.value })} maxLength={200} aria-label={`Tên vị trí dòng ${i + 1}`} /></Field>
                <Field label="Ghi chú"><input value={l.note} onChange={(e) => setLoc(l.key, { note: e.target.value })} maxLength={300} aria-label={`Ghi chú vị trí dòng ${i + 1}`} /></Field>
                <div className="flex justify-end">
                  <Button type="button" size="sm" variant="ghost" aria-label={`Xóa vị trí dòng ${i + 1}`} onClick={() => setF((x) => ({ ...x, locations: x.locations.filter((r) => r.key !== l.key) }))}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                </div>
              </div>
            ))}
          </div>
        </div>

        {problems.length > 0 && <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="alert"><ul className="list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul></div>}
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

export default function Warehouses() {
  const canWrite = useMasterWrite()
  const qc = useQueryClient()
  const [form, setForm] = useState<{ wh: WarehouseDto | null } | null>(null)
  const [confirmDel, setConfirmDel] = useState<WarehouseDto | null>(null)
  const setFlash = toastResult

  const list = useQuery({ queryKey: ['master', 'warehouses'], queryFn: () => get<WarehouseDto[]>('/master/warehouses') })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['master'] }) }
  const remove = useMutation({
    mutationFn: (w: WarehouseDto) => del(`/master/warehouses/${w.id}`),
    onSuccess: (_r, w) => { setConfirmDel(null); setFlash(`Đã xóa kho ${w.code}.`); refresh() },
  })

  const rows = list.data ?? []
  return (
    <>
      <PageHeader
        title="Kho & vị trí kho"
        subtitle="Kho hàng và các vị trí (kệ, khu) bên trong. Đơn sỉ/nội bộ chọn kho xuất từ danh sách này."
        actions={canWrite ? <Button onClick={() => { setFlash(''); setForm({ wh: null }) }}><Plus className="h-4 w-4" />Thêm kho</Button> : undefined}
      />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNotice />}
        {list.isLoading && <Spinner />}
        <ErrorBox error={list.error} onRetry={() => list.refetch()} />
        {list.data && rows.length === 0 && <Empty>Chưa có kho nào.{canWrite && ' Bấm "Thêm kho" để bắt đầu.'}</Empty>}
        <div className="grid gap-4 lg:grid-cols-2">
          {rows.map((w) => (
            <Card
              key={w.id}
              title={<span className="flex flex-wrap items-center gap-2"><WarehouseIcon className="h-4 w-4 text-ink-500" aria-hidden /><span className="font-mono text-xs">{w.code}</span><span>{w.name}</span><StatusBadge status={w.status} /></span>}
              actions={canWrite ? (
                <>
                  <Button size="sm" variant="ghost" aria-label={`Sửa kho ${w.code}`} onClick={() => { setFlash(''); setForm({ wh: w }) }}><Pencil className="h-4 w-4" />Sửa</Button>
                  <Button size="sm" variant="ghost" aria-label={`Xóa kho ${w.code}`} onClick={() => { remove.reset(); setConfirmDel(w) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                </>
              ) : undefined}
            >
              <div className="space-y-3 text-sm">
                {w.address && <p className="flex items-start gap-1.5 text-ink-700"><MapPin className="mt-0.5 h-4 w-4 shrink-0 text-ink-300" aria-hidden />{w.address}</p>}
                {w.note && <p className="text-xs text-ink-500">{w.note}</p>}
                <div>
                  <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Vị trí ({w.locations.length})</div>
                  {w.locations.length === 0
                    ? <p className="text-xs text-ink-500">Chưa khai báo vị trí nào.</p>
                    : (
                      <ul className="flex flex-wrap gap-2">
                        {w.locations.map((l) => (
                          <li key={l.id} title={l.note || undefined}><Badge tone="gray"><span className="font-mono">{l.code}</span>{l.name && <span className="ml-1 font-normal">· {l.name}</span>}</Badge></li>
                        ))}
                      </ul>
                    )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      </div>

      {form && <WarehouseFormModal wh={form.wh} onClose={() => { setForm(null); refresh() }} onSaved={(w) => { setForm(null); setFlash(`Đã lưu kho ${w.code}.`); refresh() }} />}
      {confirmDel && (
        <ConfirmDialog title="Xóa kho?" loading={remove.isPending} error={remove.error} onClose={() => setConfirmDel(null)} onConfirm={() => remove.mutate(confirmDel)}>
          <div className="space-y-2">
            <p>Xóa kho <strong>{confirmDel.code}</strong> – {confirmDel.name} cùng {confirmDel.locations.length} vị trí? Thao tác này không hoàn tác được.</p>
            <InUseHint error={remove.error} />
          </div>
        </ConfirmDialog>
      )}
    </>
  )
}
