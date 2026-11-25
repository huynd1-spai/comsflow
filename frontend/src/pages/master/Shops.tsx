import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useId, useState, type FormEvent } from 'react'
import { Button, Card, ChannelBadge, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { CHANNEL_NAME, CHANNEL_OPTIONS, CODE_HINT, CODE_RE, normCode, type MasterStatus, type ShopChannel, type ShopDto } from '../../components/master-model'
import { ConfirmDialog, ReadOnlyNotice, StatusBadge, StatusSelect, useMasterWrite } from '../../components/master-ui'
import { del, get, post, put } from '../../lib/api'

interface FormState { channel: ShopChannel; code: string; name: string; status: MasterStatus; note: string }

function ShopFormModal({ shop, onClose, onSaved }: { shop: ShopDto | null; onClose: () => void; onSaved: (s: ShopDto) => void }) {
  const [f, setF] = useState<FormState>(() => shop
    ? { channel: shop.channel, code: shop.code, name: shop.name, status: shop.status, note: shop.note }
    : { channel: 'tiktok', code: '', name: '', status: 'active', note: '' })
  const [problems, setProblems] = useState<string[]>([])
  const formId = useId()
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }))
  const save = useMutation({
    mutationFn: () => {
      const body = { ...f, code: f.code.trim(), name: f.name.trim(), note: f.note.trim() }
      return shop ? put<ShopDto>(`/master/shops/${shop.id}`, body) : post<ShopDto>('/master/shops', body)
    },
    onSuccess: onSaved,
  })
  function submit(e: FormEvent) {
    e.preventDefault()
    const errs: string[] = []
    if (!CODE_RE.test(f.code.trim())) errs.push('Mã shop không hợp lệ. ' + CODE_HINT)
    if (!f.name.trim()) errs.push('Tên shop là bắt buộc.')
    setProblems(errs)
    if (!errs.length) save.mutate()
  }
  return (
    <Modal
      open title={shop ? `Sửa shop: ${shop.code}` : 'Thêm shop / kênh bán'} onClose={onClose}
      footer={(<><Button variant="ghost" onClick={onClose}>Hủy</Button><Button type="submit" form={formId} loading={save.isPending}>{shop ? 'Lưu thay đổi' : 'Tạo shop'}</Button></>)}
    >
      <form id={formId} onSubmit={submit} className="space-y-3" noValidate>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Kênh bán *">
            <select value={f.channel} onChange={(e) => set('channel', e.target.value as ShopChannel)}>
              {CHANNEL_OPTIONS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </Field>
          <StatusSelect value={f.status} onChange={(v) => set('status', v)} />
          <Field label="Mã shop *" hint={CODE_HINT}><input value={f.code} onChange={(e) => set('code', normCode(e.target.value))} maxLength={60} required autoFocus autoComplete="off" /></Field>
          <Field label="Tên shop *"><input value={f.name} onChange={(e) => set('name', e.target.value)} maxLength={200} required /></Field>
        </div>
        <Field label="Ghi chú"><textarea rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
        {problems.length > 0 && <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" role="alert"><ul className="list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul></div>}
        <ErrorBox error={save.error} />
      </form>
    </Modal>
  )
}

export default function Shops() {
  const canWrite = useMasterWrite()
  const qc = useQueryClient()
  const [channel, setChannel] = useState('')
  const [form, setForm] = useState<{ shop: ShopDto | null } | null>(null)
  const [confirmDel, setConfirmDel] = useState<ShopDto | null>(null)
  const [flash, setFlash] = useState('')

  const list = useQuery({ queryKey: ['master', 'shops'], queryFn: () => get<ShopDto[]>('/master/shops') })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['master'] }) }
  const remove = useMutation({
    mutationFn: (s: ShopDto) => del(`/master/shops/${s.id}`),
    onSuccess: (_r, s) => { setConfirmDel(null); setFlash(`Đã xóa shop ${s.code}.`); refresh() },
  })

  const all = list.data ?? []
  const rows = all.filter((s) => !channel || s.channel === channel)
  const groups = CHANNEL_OPTIONS.map((c) => ({ ...c, items: rows.filter((s) => s.channel === c.value) })).filter((g) => g.items.length > 0)

  return (
    <>
      <PageHeader
        title="Kênh bán / Shop / Sàn"
        subtitle="Các gian hàng và kênh bán của workspace: TikTok Shop, Shopee, bán lẻ, bán sỉ, nội bộ."
        actions={canWrite ? <Button onClick={() => { setFlash(''); setForm({ shop: null }) }}><Plus className="h-4 w-4" />Thêm shop</Button> : undefined}
      />
      <div className="space-y-5">
        {!canWrite && <ReadOnlyNotice />}
        {flash && <Notice tone="success">{flash}</Notice>}
        <Card
          title={`Danh sách shop${list.data ? ` (${rows.length})` : ''}`} padded={false}
          actions={(
            <select aria-label="Lọc theo kênh" className="!w-auto" value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option value="">Mọi kênh</option>
              {CHANNEL_OPTIONS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          )}
        >
          <div className="space-y-5 p-4">
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {list.data && rows.length === 0 && <Empty>{all.length ? 'Không có shop nào thuộc kênh này.' : 'Chưa có shop nào.'}{!all.length && canWrite && ' Bấm "Thêm shop" để bắt đầu.'}</Empty>}
            {groups.map((g) => (
              <section key={g.value} aria-label={g.label}>
                <h3 className="mb-1 flex items-center gap-2 text-sm font-semibold text-ink-800">
                  {g.value === 'tiktok' || g.value === 'shopee' || g.value === 'retail' ? <ChannelBadge channel={g.value} /> : <span>{CHANNEL_NAME[g.value]}</span>}
                  <span className="text-xs font-normal text-ink-500">{g.items.length} shop</span>
                </h3>
                <Table head={[{ label: 'Mã' }, { label: 'Tên shop' }, { label: 'Trạng thái' }, { label: 'Ghi chú' }, ...(canWrite ? [{ label: 'Thao tác', right: true }] : [])]}>
                  {g.items.map((s) => (
                    <tr key={s.id}>
                      <Td className="whitespace-nowrap font-mono text-xs font-medium">{s.code}</Td>
                      <Td className="font-medium">{s.name}</Td>
                      <Td><StatusBadge status={s.status} /></Td>
                      <Td className="max-w-xs truncate text-xs text-ink-500" >{s.note || '—'}</Td>
                      {canWrite && (
                        <Td right>
                          <div className="flex justify-end gap-1">
                            <Button size="sm" variant="ghost" aria-label={`Sửa ${s.code}`} onClick={() => { setFlash(''); setForm({ shop: s }) }}><Pencil className="h-4 w-4" /><span className="hidden xl:inline">Sửa</span></Button>
                            <Button size="sm" variant="ghost" aria-label={`Xóa ${s.code}`} onClick={() => { remove.reset(); setConfirmDel(s) }}><Trash2 className="h-4 w-4 text-rose-600" /></Button>
                          </div>
                        </Td>
                      )}
                    </tr>
                  ))}
                </Table>
              </section>
            ))}
          </div>
        </Card>
      </div>

      {form && <ShopFormModal shop={form.shop} onClose={() => setForm(null)} onSaved={(s) => { setForm(null); setFlash(`Đã lưu shop ${s.code}.`); refresh() }} />}
      {confirmDel && (
        <ConfirmDialog title="Xóa shop?" loading={remove.isPending} error={remove.error} onClose={() => setConfirmDel(null)} onConfirm={() => remove.mutate(confirmDel)}>
          Xóa shop <strong>{confirmDel.code}</strong> – {confirmDel.name}? Thao tác này không hoàn tác được. Nếu chỉ muốn ngừng sử dụng, hãy đặt trạng thái <strong>Ngừng dùng</strong>.
        </ConfirmDialog>
      )}
    </>
  )
}
