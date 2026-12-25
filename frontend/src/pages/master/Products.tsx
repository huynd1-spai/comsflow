import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Spinner, Table, Td, Toast, Copyable, ActionMenu } from '../../components/ui'
import { ProductFormModal } from '../../components/master-product-form'
import { CHANNEL_NAME, type CostStatus, type OrdersSummaryLite, type ProductDto } from '../../components/master-model'
import { ConfirmDialog, ReadOnlyNotice, StatusBadge, useMasterWrite } from '../../components/master-ui'
import { useAuth } from '../../context/AuthContext'
import { usePeriod } from '../../context/PeriodContext'
import { del, get, post } from '../../lib/api'
import { fmtNum } from '../../lib/format'
import { useListState } from '../../lib/listState'

function CostBadge({ status, canFinance }: { status: CostStatus; canFinance: boolean }) {
  if (status === 'structure') return <span className="whitespace-nowrap"><Badge tone="green">Cấu trúc theo phân loại</Badge></span>
  if (status === 'unit') return <span className="whitespace-nowrap"><Badge tone="blue">Giá đơn</Badge></span>
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 whitespace-nowrap">
      <Badge tone="amber">Chưa có giá vốn</Badge>
      {canFinance && <Link to="/finance/costs" className="text-xs font-medium text-brand-600 hover:underline">Khai báo</Link>}
    </span>
  )
}

function Suggestions({ canWrite }: { canWrite: boolean }) {
  const { from, to } = usePeriod()
  const qc = useQueryClient()
  const [flash, setFlash] = useState('')
  // The endpoint is 403 for roles without orders_read; the caller only renders this card when allowed, and errors stay quiet.
  const q = useQuery({
    queryKey: ['master', 'products', 'suggestions', from, to],
    queryFn: () => get<OrdersSummaryLite>('/orders/summary', { date_from: from, date_to: to }),
    retry: false,
  })
  const create = useMutation({
    mutationFn: (codes: string[]) => post<{ created: string[] }>('/master/products/from-codes', { codes }),
    onSuccess: (r, codes) => {
      const skipped = codes.length - r.created.length
      setFlash(`Đã tạo ${r.created.length} sản phẩm${skipped > 0 ? `, bỏ qua ${skipped} mã (đã tồn tại hoặc ký tự không hợp lệ)` : ''}. Hãy bổ sung tên và khai báo giá vốn.`)
      void qc.invalidateQueries({ queryKey: ['master'] })
      void qc.invalidateQueries({ queryKey: ['orders'] })
    },
  })

  const codes = q.data?.unmapped_codes ?? []
  if (q.isError || q.isLoading || (codes.length === 0 && !flash)) return null

  return (
    <Card
      title={`Gợi ý từ đơn hàng (${codes.length} mã chưa có trong Master Data)`}
      actions={canWrite && codes.length > 1 ? <Button size="sm" variant="secondary" loading={create.isPending} onClick={() => { setFlash(''); create.mutate(codes.map((c) => c.code)) }}>Tạo tất cả</Button> : undefined}
    >
      <div className="space-y-3">
        <p className="text-xs text-ink-500">Các mã dưới đây xuất hiện trong đơn TikTok/Shopee đã nhập (kỳ đang chọn) nhưng chưa là sản phẩm, SKU hay mã giá vốn nào. Tạo sản phẩm để đơn khớp được với giá vốn.</p>
        <Toast message={flash} />
        <ErrorBox error={create.error} />
        {codes.length > 0 && (
          <Table paginate unit="sản phẩm" head={[{ label: 'Mã' }, { label: 'Kênh' }, { label: 'Số đơn', right: true }, ...(canWrite ? [{ label: 'Thao tác', right: true }] : [])]}>
            {codes.map((c) => (
              <tr key={c.code}>
                <Td className="font-mono text-xs font-medium"><Copyable value={c.code} label="mã sản phẩm">{c.code}</Copyable></Td>
                <Td className="text-xs text-ink-700">{c.channels.map((ch) => CHANNEL_NAME[ch] ?? ch).join(', ')}</Td>
                <Td right>{fmtNum(c.orders)}</Td>
                {canWrite && (
                  <Td right>
                    <Button size="sm" variant="secondary" loading={create.isPending && create.variables?.length === 1 && create.variables[0] === c.code} disabled={create.isPending}
                      onClick={() => { setFlash(''); create.mutate([c.code]) }}>Tạo sản phẩm</Button>
                  </Td>
                )}
              </tr>
            ))}
          </Table>
        )}
      </div>
    </Card>
  )
}

export default function Products() {
  const { workspace } = useAuth()
  const canWrite = useMasterWrite()
  const qc = useQueryClient()
  const [kept, keep] = useListState({ q: '', status: '' })
  const dq = kept.q
  const status = kept.status
  const setStatus = (v: string) => keep({ status: v })
  const [q, setQ] = useState(dq)
  const [form, setForm] = useState<{ product: ProductDto | null } | null>(null)
  const [confirmDel, setConfirmDel] = useState<ProductDto | null>(null)
  const [flash, setFlash] = useState('')

  useEffect(() => { const t = setTimeout(() => { if (q.trim() !== dq) keep({ q: q.trim() }) }, 300); return () => clearTimeout(t) }, [q, dq, keep])

  const list = useQuery({
    queryKey: ['master', 'products', { q: dq, status }],
    queryFn: () => get<ProductDto[]>('/master/products', { q: dq, status }),
    placeholderData: keepPreviousData,
  })
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['master'] }) }
  const remove = useMutation({
    mutationFn: (p: ProductDto) => del(`/master/products/${p.id}`),
    onSuccess: (_r, p) => { setConfirmDel(null); setFlash(`Đã xóa sản phẩm ${p.code}.`); refresh() },
  })

  const rows = list.data ?? []
  const filtered = dq !== '' || status !== ''

  return (
    <>
      <PageHeader
        title="Sản phẩm & SKU"
        subtitle="Danh mục chuẩn dùng chung cho Đơn hàng và Tài chính. Mỗi sản phẩm có nhiều SKU và liên kết tới cấu trúc giá vốn."
        actions={canWrite ? <Button onClick={() => { setFlash(''); setForm({ product: null }) }}><Plus className="h-4 w-4" />Thêm sản phẩm</Button> : undefined}
      />
      <div className="space-y-6">
        {!canWrite && <ReadOnlyNotice />}
        <Toast message={flash} />

        {workspace?.can.orders_read && <Suggestions canWrite={canWrite} />}

        <Card
          title={`Danh sách sản phẩm${list.data ? ` (${rows.length})` : ''}`} padded={false}
          actions={(
            <div className="flex flex-wrap gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden />
                <input type="search" className="!w-48 !pl-8" placeholder="Tìm mã, tên, danh mục" aria-label="Tìm sản phẩm" value={q} onChange={(e) => setQ(e.target.value)} />
              </div>
              <select aria-label="Lọc theo trạng thái" className="!w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">Mọi trạng thái</option><option value="active">Đang dùng</option><option value="inactive">Ngừng dùng</option>
              </select>
            </div>
          )}
        >
          <div className="p-4">
            {list.isLoading && <Spinner />}
            <ErrorBox error={list.error} onRetry={() => list.refetch()} />
            {list.data && rows.length === 0 && <Empty>{filtered ? 'Không có sản phẩm nào khớp bộ lọc.' : 'Chưa có sản phẩm nào.'}{!filtered && canWrite && ' Bấm "Thêm sản phẩm" để bắt đầu.'}</Empty>}
            {rows.length > 0 && (
              <Table head={[{ label: 'Mã' }, { label: 'Tên sản phẩm' }, { label: 'Danh mục' }, { label: 'ĐVT' }, { label: 'SKU', right: true }, { label: 'Trạng thái' }, { label: 'Giá vốn' }, ...(canWrite ? [{ label: 'Thao tác', right: true }] : [])]}>
                {rows.map((p) => (
                  <tr key={p.id}>
                    <Td className="whitespace-nowrap font-mono text-xs font-medium"><Copyable value={p.code} label="mã sản phẩm">{p.code}</Copyable></Td>
                    <Td>
                      <div className="font-medium">{p.name}</div>
                      {p.cost_parent_code && p.cost_parent_code !== p.code && <div className="text-xs text-ink-500">Giá vốn theo mã {p.cost_parent_code}</div>}
                    </Td>
                    <Td className="text-ink-700">{p.category || '—'}</Td>
                    <Td className="text-ink-700">{p.unit}</Td>
                    <Td right><span title={p.skus.map((s) => s.sku_code).join(', ')}>{p.skus.length}</span></Td>
                    <Td><StatusBadge status={p.status} /></Td>
                    <Td><CostBadge status={p.cost_status} canFinance={!!workspace?.can.finance} /></Td>
                    {canWrite && (
                      <Td right>
                        <ActionMenu label={`Thao tác với ${p.code}`} actions={[
                          { label: 'Sửa', icon: Pencil, onSelect: () => { setFlash(''); setForm({ product: p }) } },
                          { label: 'Xóa sản phẩm', icon: Trash2, danger: true, onSelect: () => { remove.reset(); setConfirmDel(p) } },
                        ]} />
                      </Td>
                    )}
                  </tr>
                ))}
              </Table>
            )}
            {rows.length >= 1000 && <p className="mt-2 text-xs text-ink-500">Chỉ hiển thị 1.000 sản phẩm đầu tiên; hãy dùng ô tìm kiếm để thu hẹp.</p>}
          </div>
        </Card>
      </div>

      {form && <ProductFormModal product={form.product} onClose={() => { setForm(null); refresh() }} onSaved={(p) => { setForm(null); setFlash(`Đã lưu sản phẩm ${p.code}.`); refresh() }} />}
      {confirmDel && (
        <ConfirmDialog title="Xóa sản phẩm?" loading={remove.isPending} error={remove.error} onClose={() => setConfirmDel(null)} onConfirm={() => remove.mutate(confirmDel)}>
          Xóa <strong>{confirmDel.code}</strong> – {confirmDel.name} cùng {confirmDel.skus.length} SKU của nó? Thao tác này không hoàn tác được. Nếu chỉ muốn ẩn khỏi danh mục, hãy đặt trạng thái <strong>Ngừng dùng</strong>.
        </ConfirmDialog>
      )}
    </>
  )
}
