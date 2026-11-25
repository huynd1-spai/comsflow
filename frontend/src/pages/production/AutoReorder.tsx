import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ForecastBadge, ReadOnlyNotice, useCanWrite } from '../../components/production-parts'
import { WINDOW_LABEL, fmtDateTime, fmtDec, type AutoCandidates, type AutoRunResult, type ReorderRun, type Window } from '../../components/production-model'
import { Badge, Button, Card, Empty, ErrorBox, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { get, post } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

export default function ProductionAutoReorder() {
  const qc = useQueryClient()
  const canWrite = useCanWrite()
  const [window_, setWindow] = useState<Window>('blend')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [confirm, setConfirm] = useState<'selected' | 'auto' | null>(null)
  const [result, setResult] = useState<AutoRunResult | null>(null)

  const cands = useQuery({ queryKey: ['production', 'auto', window_], queryFn: () => get<AutoCandidates>('/production/auto-reorder', { window: window_ }) })
  const runs = useQuery({ queryKey: ['production', 'auto-runs'], queryFn: () => get<ReorderRun[]>('/production/auto-reorder/runs') })
  const items = cands.data?.items ?? []
  const autoCount = items.filter((r) => r.auto_enabled && !r.covered).length

  const run = useMutation({
    mutationFn: (mode: 'selected' | 'auto') => post<AutoRunResult>('/production/auto-reorder/run', { window: window_, product_codes: mode === 'selected' ? [...selected] : undefined }),
    onSuccess: (r) => { setConfirm(null); setResult(r); setSelected(new Set()); void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  const toggle = (c: string) => setSelected((s) => { const n = new Set(s); if (n.has(c)) n.delete(c); else n.add(c); return n })

  return (
    <>
      <PageHeader title="Nhập hàng tự động" subtitle="Danh sách sản phẩm đã xuống dưới điểm đặt hàng và số lượng gợi ý; kiểm tra rồi tạo lệnh Nháp." />
      <div className="space-y-4">
        <ReadOnlyNotice />
        <Notice tone="info">
          <b>Không có tiến trình chạy nền.</b> Hệ thống chỉ kiểm tra khi bạn bấm "Chạy kiểm tra" ở trang này. Mỗi lần chạy chỉ tạo lệnh <b>Nháp</b> (không tự phát hành, không đụng tồn kho) và ghi nhật ký bên dưới.
          Chạy lại nhiều lần không tạo trùng: sản phẩm đã có lệnh Nháp hoặc lệnh đang chạy đủ bao phủ nhu cầu sẽ được bỏ qua. Cờ "tự động" của từng sản phẩm đặt ở <Link to="/production/config" className="underline">Thiết lập sản phẩm</Link>.
        </Notice>

        {result && (
          <Notice tone={result.orders.length ? 'success' : 'warning'}>
            <div className="font-medium">Lần chạy #{result.run.id}: tạo {result.orders.length} lệnh Nháp, bỏ qua {result.run.skipped.length} sản phẩm.</div>
            {result.orders.length > 0 && <div>{result.orders.map((o) => <Link key={o.id} to="/production/orders" className="mr-3 underline">{o.number}</Link>)}</div>}
            {result.run.skipped.length > 0 && <ul className="mt-1 list-disc pl-5">{result.run.skipped.map((s) => <li key={s.product_code}><b>{s.product_code}</b>: {s.reason}</li>)}</ul>}
          </Notice>
        )}

        <Card title="Sản phẩm dưới điểm đặt hàng" actions={canWrite && <>
          <Button variant="secondary" disabled={selected.size === 0} onClick={() => { run.reset(); setConfirm('selected') }}><Play className="h-4 w-4" />Chạy kiểm tra cho mục đã chọn ({selected.size})</Button>
          <Button disabled={autoCount === 0} onClick={() => { run.reset(); setConfirm('auto') }}><Play className="h-4 w-4" />Chạy theo cờ tự động ({autoCount})</Button></>}>
          <div className="mb-3 flex flex-wrap items-end gap-3">
            <label className="field block min-w-[12rem]"><span>Tốc độ bán tính theo</span>
              <select value={window_} onChange={(e) => setWindow(e.target.value as Window)}>{(Object.keys(WINDOW_LABEL) as Window[]).map((w) => <option key={w} value={w}>{WINDOW_LABEL[w]}</option>)}</select></label>
            {cands.data && <span className="pb-2 text-xs text-ink-500">Tính đến {fmtDate(cands.data.as_of)}; doanh số mới nhất đã nhập: {fmtDate(cands.data.last_sale_date)}</span>}
          </div>
          <ErrorBox error={cands.error} />
          {cands.isLoading && <Spinner />}
          {cands.data && (items.length === 0 ? <Empty>Không có sản phẩm nào dưới điểm đặt hàng. Tồn kho hiện đủ cho thời gian sản xuất theo tốc độ bán.</Empty> : (
            <Table head={[{ label: '' }, { label: 'Sản phẩm' }, { label: 'Tồn + đang về', right: true }, { label: 'Điểm đặt hàng', right: true }, { label: 'Bán / ngày', right: true }, { label: 'Gợi ý', right: true }, { label: 'NCC mặc định' }, { label: 'Trạng thái' }]}>
              {items.map((r) => (
                <tr key={r.product_code}>
                  <Td>{canWrite && <input type="checkbox" checked={selected.has(r.product_code)} onChange={() => toggle(r.product_code)} aria-label={`Chọn ${r.product_code}`} />}</Td>
                  <Td><b>{r.product_code}</b><div className="text-xs text-ink-500">{r.name}</div></Td>
                  <Td right>{fmtNum(r.on_hand)} + {fmtNum(r.incoming)}</Td><Td right>{fmtNum(r.reorder_point)}</Td><Td right>{fmtDec(r.velocity.used)}</Td>
                  <Td right className="font-semibold">{fmtNum(r.suggested_qty)}{r.draft_qty > 0 && <div className="text-xs font-normal text-ink-500">nháp: {fmtNum(r.draft_qty)}</div>}</Td>
                  <Td>{r.supplier_name ?? <span className="text-ink-300">Chưa có</span>}</Td>
                  <Td><ForecastBadge status={r.status} /> {r.auto_enabled && <Badge tone="brand">Tự động</Badge>} {r.covered && <Badge tone="green">Đã có lệnh bao phủ</Badge>}</Td>
                </tr>
              ))}
            </Table>
          ))}
        </Card>

        <Card title="Nhật ký các lần chạy" padded={false}>
          {runs.isLoading && <Spinner />}
          {runs.data && (runs.data.length === 0 ? <div className="p-4"><Empty>Chưa chạy lần nào.</Empty></div> : (
            <Table head={[{ label: 'Lần chạy' }, { label: 'Thời điểm' }, { label: 'Ứng viên', right: true }, { label: 'Lệnh Nháp đã tạo' }, { label: 'Bỏ qua' }]}>
              {runs.data.map((r) => (
                <tr key={r.id}>
                  <Td>#{r.id}<div className="text-xs text-ink-500">{r.params.mode}</div></Td><Td>{fmtDateTime(r.at)}</Td><Td right>{r.candidates}</Td>
                  <Td>{r.created_orders.length === 0 ? <span className="text-ink-300">Không</span> : r.created_orders.map((o) => <div key={o.id}><b>{o.number}</b> <span className="text-xs text-ink-500">{o.lines.map((l) => `${l.product_code}×${fmtNum(l.qty)}`).join(', ')}</span></div>)}</Td>
                  <Td>{r.skipped.length === 0 ? <span className="text-ink-300">—</span> : r.skipped.map((s) => <div key={s.product_code} className="text-xs"><b>{s.product_code}</b>: {s.reason}</div>)}</Td>
                </tr>
              ))}
            </Table>
          ))}
        </Card>
      </div>

      <Modal open={!!confirm} title="Chạy kiểm tra nhập hàng" onClose={() => setConfirm(null)}
        footer={<><Button variant="secondary" onClick={() => setConfirm(null)}>Đóng</Button><Button loading={run.isPending} onClick={() => confirm && run.mutate(confirm)}>Tạo lệnh Nháp</Button></>}>
        <div className="space-y-3 text-sm">
          <p>{confirm === 'selected' ? `Kiểm tra ${selected.size} sản phẩm đã chọn` : `Kiểm tra ${autoCount} sản phẩm đang bật cờ tự động`} và tạo lệnh sản xuất <b>Nháp</b>, mỗi nhà cung cấp mặc định một lệnh.</p>
          <p className="text-ink-500">Sản phẩm đã có lệnh Nháp/đang chạy bao phủ nhu cầu sẽ bị bỏ qua. Bạn xem lại và phát hành từng lệnh ở trang Lệnh sản xuất.</p>
          <ErrorBox error={run.error} />
        </div>
      </Modal>
    </>
  )
}
