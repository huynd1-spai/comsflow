// "Nhập từ app V25": loads a Lark Base export (.base) of the team's previous returns app into this workspace.
// Always previews first (nothing is written), then the manager applies; running it again changes nothing.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FileUp } from 'lucide-react'
import { useState } from 'react'
import { upload } from '../lib/api'
import { fmtNum } from '../lib/format'
import { useReturnWarehouses } from './returns-parts'
import { Badge, Button, Card, ErrorBox, Field, Notice, Stat, Table, Td, useConfirm } from './ui'

interface TableRow { base_rows: number; created: number; updated: number; unchanged: number; skipped: number; skipped_reasons: Record<string, number> }
interface Report {
  mode: 'dry-run' | 'apply'; warehouse: { id: number; name: string; how: string }; shop: string
  file: { sha256: string; bytes: number }
  tables: Record<string, TableRow>
  cases: Record<string, number | Record<string, number>>
  anomalies: { code: string; message: string; count: number }[]; notes: string[]
}
const TABLE_NAME: Record<string, string> = {
  Returns_And_Failed_Orders: 'Hồ sơ hoàn và đơn hủy/bom (bảng 1)', Returns_And_Failed_Orders_02: 'Hồ sơ hoàn và đơn hủy/bom (bảng 2)', Warehouse_Status_Config: 'Cấu hình trạng thái kho',
  Import_Logs: 'Lịch sử nhập file', Return_Delivery_Contacts: 'Danh bạ shipper / bưu cục', Return_Delivery_History: 'Lịch sử đối soát giao hoàn', Reporting_Denominators: 'Mẫu số tỷ lệ hoàn',
  After_Sales_Tickets: 'Phiếu hậu mãi hoàn tiền', After_Sales_Config: 'Cấu hình hậu mãi', After_Sales_History: 'Lịch sử hậu mãi', App_Employee_Accounts: 'Tài khoản nhân viên (chỉ tham chiếu)',
  Refund_Classification_History: 'Lịch sử phân loại hoàn tiền', App_Employee_History: 'Lịch sử tài khoản',
}
const CASE_NAME: Record<string, string> = { groups: 'Hồ sơ trong file', lines: 'Dòng SKU', created: 'Hồ sơ mới', linked_existing: 'Gắn vào hồ sơ đã có', updated_extras: 'Cập nhật thông tin V25', unchanged: 'Không đổi', items_created: 'Dòng hàng mới', parcels_created: 'Kiện mới', receipts_created: 'Bản ghi nhận mới' }

export function V25Import() {
  const qc = useQueryClient()
  const warehouses = useReturnWarehouses()
  const [ask, askDialog] = useConfirm()
  const [file, setFile] = useState<File | null>(null)
  const [warehouse, setWarehouse] = useState('')
  const [shop, setShop] = useState('')
  const [report, setReport] = useState<Report | null>(null)
  const form = (extra?: Record<string, string>) => {
    const fd = new FormData()
    fd.append('file', file!)
    if (warehouse) fd.append('warehouse_id', warehouse)
    if (shop.trim()) fd.append('shop', shop.trim())
    Object.entries(extra ?? {}).forEach(([k, v]) => fd.append(k, v))
    return fd
  }
  const preview = useMutation({ mutationFn: () => upload<Report>('/returns/v25-import/preview', form()), onSuccess: setReport })
  const apply = useMutation({ meta: { success: 'Đã nhập dữ liệu từ app V25.' },
    mutationFn: () => upload<Report>('/returns/v25-import/apply', form(report ? { expected_sha256: report.file.sha256 } : undefined)),
    onSuccess: (r) => { setReport(r); void qc.invalidateQueries({ queryKey: ['returns'] }) } })
  const stale = () => setReport(null)
  const pending = report?.mode === 'dry-run'
  const changes = report ? Object.values(report.tables).reduce((n, t) => n + t.created + t.updated, 0) + (Number(report.cases.created) || 0) + (Number(report.cases.updated_extras) || 0) : 0
  return (
    <div className="space-y-4">
      <Notice tone="info">Dùng file <b>.base</b> xuất từ Lark Base của app hoàn hàng V25. Hệ thống xem trước toàn bộ trước khi ghi. Chạy lại cùng file không tạo trùng. Ảnh kiểm hàng là tệp đính kèm của Lark nên không có trong file xuất, chỉ nhập số lượng ảnh. Dữ liệu cá nhân (tên khách, SĐT, ngân hàng) chỉ chủ sở hữu, quản trị và quản lý xem được.</Notice>
      <Card title="Chọn file và kho">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="File .base" required><input type="file" accept=".base,application/json" onChange={(e) => { setFile(e.target.files?.[0] ?? null); stale() }} /></Field>
          <Field label="Kho nhận hàng hoàn" hint="Để trống: kho hoạt động đầu tiên."><select value={warehouse} onChange={(e) => { setWarehouse(e.target.value); stale() }}><option value="">Tự chọn</option>{(warehouses.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></Field>
          <Field label="Tên gian hàng" hint="App V25 không có gian hàng. Để trống nếu chỉ có một."><input value={shop} maxLength={120} onChange={(e) => { setShop(e.target.value); stale() }} /></Field>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <Button type="button" disabled={!file} loading={preview.isPending} onClick={() => preview.mutate()}><FileUp className="h-4 w-4" />Xem trước (chưa ghi gì)</Button>
          {pending && <Button type="button" variant="secondary" disabled={!changes} loading={apply.isPending}
            onClick={() => ask({ title: 'Nhập dữ liệu từ app V25?', confirmLabel: 'Nhập dữ liệu', body: <>Ghi {fmtNum(changes)} bản ghi mới hoặc cập nhật vào workspace này, kho <b>{report!.warehouse.name}</b>. Chạy lại cùng file sẽ không tạo trùng.</>, onConfirm: () => apply.mutate() })}>Nhập vào ERP</Button>}
        </div>
        <ErrorBox error={preview.error ?? apply.error} />
      </Card>
      {report && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={pending ? 'amber' : 'green'}>{pending ? 'Mới xem trước, chưa ghi' : 'Đã ghi vào ERP'}</Badge>
            <span className="text-sm text-ink-500">Kho {report.warehouse.name}{report.shop ? ` · gian hàng ${report.shop}` : ''} · {fmtNum(report.file.bytes / 1024)} KB</span>
          </div>
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
            {Object.entries(report.cases).filter(([, v]) => typeof v === 'number').slice(0, 5).map(([k, v]) => <Stat key={k} label={CASE_NAME[k] ?? k} value={fmtNum(Number(v))} />)}
          </div>
          <Card title="Đối chiếu từng bảng của Base" padded={false}>
            <Table head={[{ label: 'Bảng' }, { label: 'Dòng trong Base', right: true }, { label: 'Mới', right: true }, { label: 'Cập nhật', right: true }, { label: 'Không đổi', right: true }, { label: 'Bỏ qua', right: true }]}>
              {Object.entries(report.tables).map(([name, t]) => (
                <tr key={name}><Td>{TABLE_NAME[name] ?? name}</Td><Td right>{fmtNum(t.base_rows)}</Td><Td right>{fmtNum(t.created)}</Td><Td right>{fmtNum(t.updated)}</Td><Td right>{fmtNum(t.unchanged)}</Td>
                  <Td right>{fmtNum(t.skipped)}{t.skipped > 0 && <span className="ml-1 text-xs text-ink-500">({Object.keys(t.skipped_reasons).join(', ')})</span>}</Td></tr>
              ))}
            </Table>
          </Card>
          {report.anomalies.length > 0 && <Notice tone="warning"><b>Cần lưu ý:</b><ul className="list-disc pl-5">{report.anomalies.map((a) => <li key={a.code}>{a.message} ({fmtNum(a.count)})</li>)}</ul></Notice>}
          {report.notes.length > 0 && <Notice tone="info"><ul className="list-disc pl-5">{report.notes.map((n) => <li key={n}>{n}</li>)}</ul></Notice>}
        </>
      )}
      {askDialog}
    </div>
  )
}
