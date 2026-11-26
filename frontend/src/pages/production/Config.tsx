// "Cấu hình & dữ liệu": data imports in one place, colour-spelling rules and who may do what.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PlannerImportModal, StockImportModal } from '../../components/production-supply'
import { ExportButtons, ReadOnlyNotice, usePermissions } from '../../components/production-parts'
import { Button, Card, Empty, ErrorBox, Notice, PageHeader, Table, Td } from '../../components/ui'
import { get, put } from '../../lib/api'

type Maps = Record<string, [string, string][]>
const toText = (maps: Maps) => Object.entries(maps).flatMap(([code, rules]) => rules.map(([from, to]) => `${code} | ${from} | ${to}`)).join('\n')
function fromText(text: string): Maps {
  const maps: Maps = {}
  text.split('\n').map((l) => l.trim()).filter(Boolean).forEach((line, i) => {
    const parts = line.split('|').map((p) => p.trim())
    if (parts.length !== 3 || parts.some((p) => !p)) throw new Error(`Dòng ${i + 1}: cần dạng "MÃ | cách viết trên file | tên màu chuẩn".`)
    const code = parts[0].toUpperCase()
    ;(maps[code] ??= []).push([parts[1], parts[2]])
  })
  return maps
}

export default function ProductionConfig() {
  const qc = useQueryClient()
  const perms = usePermissions()
  const [dialog, setDialog] = useState<'stock' | 'planner' | null>(null)
  const [flash, setFlash] = useState('')
  const [text, setText] = useState<string | null>(null)
  const maps = useQuery({ queryKey: ['production', 'color-maps'], queryFn: () => get<{ maps: Maps }>('/production/color-maps') })
  const aliases = useQuery({ queryKey: ['production', 'aliases'], queryFn: () => get<{ sku: string; raw_color: string; color: string }[]>('/production/color-aliases') })
  const save = useMutation({
    mutationFn: () => put<{ maps: Maps }>('/production/color-maps', { maps: fromText(text ?? '') }),
    onSuccess: () => { setText(null); setFlash('Đã lưu quy tắc màu. Quy tắc áp dụng cho các file nhập sau này.'); void qc.invalidateQueries({ queryKey: ['production', 'color-maps'] }) },
  })
  return (
    <>
      <PageHeader title="Cấu hình & dữ liệu" subtitle="Nguồn dữ liệu của phân hệ Sản xuất. Mọi dữ liệu đến từ file tải lên hoặc nhập tay; chưa có kết nối API." />
      <div className="space-y-4">
        <ReadOnlyNotice need="plan" />
        {flash && <Notice tone="success">{flash}</Notice>}
        <Card title="Nhập dữ liệu">
          <div className="space-y-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              {perms.admin && <Button variant="secondary" onClick={() => setDialog('stock')}>Nhập toàn bộ file tồn kho</Button>}
              {perms.plan && <Button variant="secondary" onClick={() => setDialog('planner')}>Nhập file kế hoạch (SKU mới)</Button>}
              <Link className="font-semibold text-brand-700 underline" to="/production/analysis">Nhập file đơn hàng TikTok →</Link>
            </div>
            <p className="text-ink-500">Cập nhật tồn cho một số SKU: chọn SKU ở trang Dự kiến sản xuất rồi bấm "Cập nhật tồn từ file".</p>
            <div><ExportButtons kind="skus" label="Xuất kế hoạch" /></div>
          </div>
        </Card>
        <Card title="Quy tắc đổi tên màu khi đọc file TikTok">
          <div className="space-y-2 text-sm">
            <p className="text-ink-500">Mỗi dòng: <code>MÃ | cách viết trên file (bắt đầu bằng) | tên màu chuẩn</code>. So khớp không dấu, bỏ khoảng trắng.</p>
            <ErrorBox error={maps.error} />
            <textarea rows={10} className="font-mono !text-xs" aria-label="Quy tắc đổi tên màu" disabled={!perms.plan} value={text ?? (maps.data ? toText(maps.data.maps) : '')} onChange={(e) => { setText(e.target.value); save.reset() }} />
            {perms.plan && <div className="flex gap-2"><Button disabled={text === null} loading={save.isPending} onClick={() => save.mutate()}>Lưu quy tắc</Button>{text !== null && <Button variant="ghost" onClick={() => { setText(null); save.reset() }}>Hoàn tác</Button>}</div>}
            <ErrorBox error={save.error} />
          </div>
        </Card>
        <Card title="Quy ước màu đã ghi nhớ khi nhập hàng về" padded={false}>
          {!aliases.data?.length ? <div className="p-4"><Empty>Chưa có quy ước nào.</Empty></div> : (
            <Table head={[{ label: 'Mã' }, { label: 'Viết trên phiếu' }, { label: 'Màu trong danh mục' }]}>{aliases.data.map((a) => <tr key={`${a.sku}-${a.raw_color}`}><Td>{a.sku}</Td><Td>{a.raw_color}</Td><Td>{a.color}</Td></tr>)}</Table>
          )}
        </Card>
        <Card title="Quyền trong phân hệ Sản xuất" padded={false}>
          <Table head={[{ label: 'Vai trò' }, { label: 'Xem' }, { label: 'Kế hoạch & nhập liệu' }, { label: 'Tạo / sửa / hủy lệnh' }, { label: 'Xóa / khôi phục' }, { label: 'Nhận hàng' }, { label: 'Đảo phiếu, nhập toàn bộ tồn' }]}>
            {([['owner, admin', 1, 1, 1, 1, 1, 1], ['manager (lập kế hoạch)', 1, 1, 1, 1, 1, 0], ['warehouse (thủ kho)', 1, 0, 0, 0, 1, 0], ['accountant', 1, 0, 0, 0, 0, 0], ['viewer', 0, 0, 0, 0, 0, 0]] as const).map(([role, ...flags]) =>
              <tr key={role}><Td>{role}</Td>{flags.map((x, i) => <Td key={i}>{x ? '✓' : '—'}</Td>)}</tr>)}
          </Table>
          <p className="px-4 py-2 text-xs text-ink-500">Máy chủ kiểm tra quyền ở mỗi thao tác. Cấp vai trò ở Master Data › Tài khoản & phân quyền.</p>
        </Card>
      </div>
      {dialog === 'stock' && <StockImportModal ids={null} onClose={() => setDialog(null)} onDone={(m) => { setDialog(null); setFlash(m) }} />}
      {dialog === 'planner' && <PlannerImportModal onClose={() => setDialog(null)} onDone={(m) => { setDialog(null); setFlash(m) }} />}
    </>
  )
}
