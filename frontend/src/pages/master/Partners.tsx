import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, Card, Empty, ErrorBox, PageHeader, Spinner, Table, Td, toastResult, ActionMenu, CopyButton } from '../../components/ui'
import { EXTRA_FIELDS, PartnerFormModal } from '../../components/master-partner-form'
import { PARTNER_TYPES, type PartnerDto, type PartnerType } from '../../components/master-model'
import { ConfirmDialog, InUseHint, ReadOnlyNotice, StatusBadge, useMasterWrite } from '../../components/master-ui'
import { del, get } from '../../lib/api'
import { useListState } from '../../lib/listState'

const extraText = (p: PartnerDto): string =>
  EXTRA_FIELDS[p.type].map((d) => {
    const v = p.extra?.[d.key]
    if (v == null || v === '') return ''
    return `${d.label}: ${v}${d.kind === 'percent' ? '%' : ''}`
  }).filter(Boolean).join(' · ')

export default function Partners() {
  const canWrite = useMasterWrite()
  const qc = useQueryClient()
  const [kept, keep] = useListState({ type: 'koc', q: '' })
  const type = kept.type as PartnerType
  const setType = (v: PartnerType) => keep({ type: v })
  const dq = kept.q
  const [q, setQ] = useState(dq)
  const [form, setForm] = useState<{ partner: PartnerDto | null } | null>(null)
  const [confirmDel, setConfirmDel] = useState<PartnerDto | null>(null)
  const setFlash = toastResult

  useEffect(() => { const t = setTimeout(() => { if (q.trim() !== dq) keep({ q: q.trim() }) }, 300); return () => clearTimeout(t) }, [q, dq, keep])

  const list = useQuery({
    queryKey: ['master', 'partners', type, dq],
    queryFn: () => get<PartnerDto[]>('/master/partners', { type, q: dq }),
    placeholderData: keepPreviousData,
  })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['master'] }) }
  const remove = useMutation({
    mutationFn: (p: PartnerDto) => del(`/master/partners/${p.id}`),
    onSuccess: (_r, p) => { setConfirmDel(null); setFlash(`Đã xóa đối tác ${p.code}.`); refresh() },
  })

  const rows = list.data ?? []
  const label = PARTNER_TYPES.find((t) => t.value === type)?.label ?? type

  return (
    <>
      <PageHeader
        title="Đối tác"
        subtitle="KOC, Agency, nhà cung cấp, đơn vị vận chuyển và khách sỉ dùng chung cho Đơn hàng."
        actions={canWrite ? <Button onClick={() => { setFlash(''); setForm({ partner: null }) }}><Plus className="h-4 w-4" />Thêm đối tác</Button> : undefined}
      />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNotice />}

        <div role="tablist" aria-label="Loại đối tác" className="flex gap-1 overflow-x-auto border-b border-ink-100">
          {PARTNER_TYPES.map((t) => (
            <button
              key={t.value} type="button" role="tab" id={`tab-${t.value}`} aria-selected={type === t.value} aria-controls="partner-panel"
              onClick={() => setType(t.value)}
              className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium transition ${type === t.value ? 'border-brand-500 text-brand-700' : 'border-transparent text-ink-500 hover:text-ink-800'}`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div id="partner-panel" role="tabpanel" aria-labelledby={`tab-${type}`}>
          <Card
            title={`${label}${list.data ? ` (${rows.length})` : ''}`} padded={false}
            actions={(
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden />
                <input type="search" className="!w-52 !pl-8" placeholder="Tìm mã, tên, SĐT" aria-label="Tìm đối tác" value={q} onChange={(e) => setQ(e.target.value)} />
              </div>
            )}
          >
            <div className="p-4">
              {list.isLoading && <Spinner />}
              <ErrorBox error={list.error} onRetry={() => list.refetch()} />
              {list.data && rows.length === 0 && <Empty>{dq ? 'Không có đối tác nào khớp tìm kiếm.' : `Chưa có đối tác loại ${label}.`}{!dq && canWrite && ' Bấm "Thêm đối tác" để bắt đầu.'}</Empty>}
              {rows.length > 0 && (
                <Table paginate unit="đối tác" head={[{ label: 'Mã' }, { label: 'Tên' }, { label: 'Liên hệ' }, { label: 'Thông tin riêng' }, { label: 'Trạng thái' }, ...(canWrite ? [{ label: 'Thao tác', right: true }] : [])]}>
                  {rows.map((p) => (
                    <tr key={p.id}>
                      <Td className="whitespace-nowrap font-mono text-xs font-medium"><span className="inline-flex items-center gap-1">{p.code}<CopyButton value={p.code} label="mã đối tác" /></span></Td>
                      <Td>
                        <div className="font-medium">{p.name}</div>
                        {p.tax_code && <div className="text-xs text-ink-500">MST {p.tax_code}</div>}
                      </Td>
                      <Td className="text-xs text-ink-700">
                        {p.phone && <div className="whitespace-nowrap">{p.phone}</div>}
                        {p.email && <div>{p.email}</div>}
                        {p.address && <div className="text-ink-500">{p.address}</div>}
                        {!p.phone && !p.email && !p.address && '—'}
                      </Td>
                      <Td className="text-xs text-ink-700">{extraText(p) || '—'}</Td>
                      <Td><StatusBadge status={p.status} /></Td>
                      {canWrite && (
                        <Td right>
                          <ActionMenu label={`Thao tác với ${p.code}`} actions={[
                            { label: 'Sửa', icon: Pencil, onSelect: () => { setFlash(''); setForm({ partner: p }) } },
                            { label: 'Xóa đối tác', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setConfirmDel(p) } },
                          ]} />
                        </Td>
                      )}
                    </tr>
                  ))}
                </Table>
              )}
            </div>
          </Card>
        </div>
      </div>

      {form && (
        <PartnerFormModal
          partner={form.partner} defaultType={type} onClose={() => setForm(null)}
          onSaved={(p) => { setForm(null); setType(p.type); setFlash(`Đã lưu đối tác ${p.code}.`); refresh() }}
        />
      )}
      {confirmDel && (
        <ConfirmDialog title="Xóa đối tác?" loading={remove.isPending} error={remove.error} onClose={() => setConfirmDel(null)} onConfirm={() => remove.mutate(confirmDel)}>
          <div className="space-y-2">
            <p>Xóa đối tác <strong>{confirmDel.code}</strong> – {confirmDel.name}? Thao tác này không hoàn tác được.</p>
            <InUseHint error={remove.error} />
          </div>
        </ConfirmDialog>
      )}
    </>
  )
}
