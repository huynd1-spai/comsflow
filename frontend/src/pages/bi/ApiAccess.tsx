import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, KeyRound, Plus, ShieldOff } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, Empty, ErrorBox, Field, Modal, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { fmtDateTime, type ApiKeyRow, type ApiKeysResponse } from '../../components/bi-model'
import { useAuth } from '../../context/AuthContext'
import { del, get, post } from '../../lib/api'

interface Created extends ApiKeyRow { secret: string; notice: string }
const STATUS = { active: { label: 'Đang dùng', tone: 'green' }, revoked: { label: 'Đã thu hồi', tone: 'gray' }, expired: { label: 'Hết hạn', tone: 'amber' } } as const
const EXPIRY = [['', 'Không hết hạn'], ['30', '30 ngày'], ['90', '90 ngày'], ['365', '1 năm']] as const
const ENDPOINTS: [string, string, string, string][] = [
  ['GET', '/me', '—', 'Thông tin key đang dùng: tên, scope, workspace, hạn dùng.'],
  ['GET', '/orders/summary?date_from=&date_to=', 'read:orders', 'Tổng số đơn và doanh thu theo kênh (không gồm Nháp/Hủy/Hoàn).'],
  ['GET', '/orders?date_from=&date_to=&channel=&status=&limit=&offset=', 'read:orders', 'Danh sách đơn: kênh, số đơn, ngày, trạng thái, số lượng, doanh thu, mã sản phẩm. Không có tên/SĐT/địa chỉ khách.'],
  ['GET', '/products?status=&limit=&offset=', 'read:products', 'Sản phẩm và SKU (mã, tên, phân loại, giá niêm yết, mã vạch).'],
  ['GET', '/stock?warehouse_id=', 'read:stock', 'Tồn kho theo mã sản phẩm (tổng các giao dịch kho).'],
  ['GET', '/kpis?date_from=&date_to=', 'read:kpis', 'KPI các phân hệ. Số liệu tài chính (GMV, lợi nhuận, tỷ lệ chi phí) không được cung cấp qua API key.'],
]

export default function BiApiAccess() {
  const { workspace } = useAuth()
  const admin = !!workspace?.can.modules.bi.write
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['bi', 'api-keys'], queryFn: () => get<ApiKeysResponse>('/bi/api-keys'), enabled: admin })
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [scopes, setScopes] = useState<string[]>(['read:orders'])
  const [expiry, setExpiry] = useState('')
  const [created, setCreated] = useState<Created | null>(null)
  const [copied, setCopied] = useState(false)
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null)

  const create = useMutation({ meta: { success: 'Đã tạo khóa API.' },
    mutationFn: () => post<Created>('/bi/api-keys', { name, scopes, expires_in_days: expiry ? Number(expiry) : null }),
    onSuccess: (r) => { setCreated(r); setCreating(false); setName(''); setCopied(false); void qc.invalidateQueries({ queryKey: ['bi', 'api-keys'] }) },
  })
  const revoke = useMutation({ meta: { success: 'Đã thu hồi khóa API.' }, mutationFn: (id: string) => del(`/bi/api-keys/${id}`), onSuccess: () => { setRevoking(null); void qc.invalidateQueries({ queryKey: ['bi', 'api-keys'] }) } })
  const base = `${window.location.origin}/api/bi/public/v1`
  const secret = created?.secret ?? 'cfk_xxxxxxxx_<secret>'
  const curl = `curl -H "X-API-Key: ${secret}" \\\n  "${base}/orders/summary?date_from=2026-11-01&date_to=2026-11-30"`

  return (
    <>
      <PageHeader title="API / tích hợp" subtitle="API chỉ đọc cho công cụ BI hoặc hệ thống khác, xác thực bằng khóa API." actions={admin ? <Button onClick={() => { setCreating(true); create.reset() }}><Plus className="h-4 w-4" />Tạo khóa API</Button> : undefined} />
      <div className="space-y-6">
        <Notice tone="info">API chỉ <strong>đọc</strong>, không thay đổi dữ liệu và không gọi ra bên ngoài (không webhook). Mỗi khóa gắn với một workspace, chỉ thấy dữ liệu workspace đó và chỉ dùng được các phạm vi (scope) được cấp. Khóa dừng hoạt động khi bị thu hồi, hết hạn hoặc khi người tạo không còn là Owner/Admin.</Notice>

        {created && (
          <Card title={<span className="flex items-center gap-2"><KeyRound className="h-4 w-4" />Khóa vừa tạo: {created.name}</span>}>
            <div className="space-y-3">
              <Notice tone="warning"><strong>Sao chép ngay: đây là lần duy nhất khóa được hiển thị.</strong> Hệ thống chỉ lưu bản băm (SHA-256), không thể xem lại. Nếu mất, hãy thu hồi và tạo khóa mới.</Notice>
              <div className="flex flex-wrap items-center gap-2">
                <code className="break-all rounded-lg bg-ink-900 px-3 py-2 text-sm text-ink-50" data-testid="api-secret">{created.secret}</code>
                <Button variant="secondary" onClick={async () => { try { await navigator.clipboard.writeText(created.secret); setCopied(true) } catch { setCopied(false) } }}><Copy className="h-4 w-4" />{copied ? 'Đã chép' : 'Sao chép'}</Button>
                <Button variant="ghost" onClick={() => setCreated(null)}>Tôi đã lưu khóa</Button>
              </div>
            </div>
          </Card>
        )}

        {admin ? (
          <Card title="Khóa API của workspace" padded={false}>
            {q.isLoading ? <div className="p-4"><Spinner /></div> : (q.data?.keys.length ?? 0) === 0 ? <div className="p-4"><Empty>Chưa có khóa API nào.</Empty></div> : (
              <Table paginate unit="khóa" pageParam="p65" head={[{ label: 'Tên' }, { label: 'Khóa' }, { label: 'Phạm vi' }, { label: 'Trạng thái' }, { label: 'Lần dùng cuối' }, { label: 'Hết hạn' }, { label: '' }]}>
                {q.data!.keys.map((k) => (
                  <tr key={k.id}>
                    <Td><div className="font-medium">{k.name}</div><div className="text-xs text-ink-500">{k.created_by_name} · {fmtDateTime(k.created_at)}</div></Td>
                    <Td><code className="text-xs">{k.display}</code></Td>
                    <Td className="text-xs">{k.scopes.join(', ')}</Td>
                    <Td><Badge tone={STATUS[k.status].tone}>{STATUS[k.status].label}</Badge></Td>
                    <Td>{k.last_used_at ? fmtDateTime(k.last_used_at) : 'Chưa dùng'}</Td>
                    <Td>{k.expires_at ? fmtDateTime(k.expires_at) : '—'}</Td>
                    <Td>{k.status === 'active' && <Button size="sm" variant="ghost" onClick={() => setRevoking(k)}><ShieldOff className="h-3.5 w-3.5" />Thu hồi</Button>}</Td>
                  </tr>
                ))}
              </Table>
            )}
            <ErrorBox error={q.error} onRetry={() => q.refetch()} />
          </Card>
        ) : <Notice tone="warning">Chỉ Owner và Admin được tạo, xem và thu hồi khóa API. Bạn vẫn có thể xem tài liệu bên dưới.</Notice>}

        <Card title="Tài liệu API (phiên bản v1)">
          <div className="space-y-4 text-sm">
            <p>Địa chỉ gốc: <code className="rounded bg-ink-100 px-1.5 py-0.5">{base}</code>. Gửi khóa trong header <code className="rounded bg-ink-100 px-1.5 py-0.5">X-API-Key</code>. Phản hồi là JSON; ngày theo định dạng <code>YYYY-MM-DD</code>, kỳ tối đa 400 ngày, tiền là số nguyên VND.</p>
            <Table head={[{ label: 'Phương thức' }, { label: 'Đường dẫn' }, { label: 'Scope' }, { label: 'Mô tả' }]}>
              {ENDPOINTS.map(([m, p, s, d]) => <tr key={p}><Td>{m}</Td><Td><code className="text-xs">{p}</code></Td><Td className="whitespace-nowrap text-xs">{s}</Td><Td className="text-xs">{d}</Td></tr>)}
            </Table>
            <div>
              <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-500">Ví dụ curl</div>
              <pre className="overflow-x-auto rounded-lg bg-ink-900 p-3 text-xs text-ink-50" tabIndex={0}>{curl}</pre>
            </div>
            <ul className="list-disc space-y-1 pl-5 text-ink-700">
              <li>Giới hạn <strong>{q.data?.rate_limit.requests ?? 60} yêu cầu / {q.data?.rate_limit.per_seconds ?? 60} giây</strong> cho mỗi khóa (đếm trong bộ nhớ máy chủ). Vượt giới hạn trả <code>429</code> kèm <code>Retry-After</code>; header <code>X-RateLimit-Remaining</code> cho biết số lần còn lại.</li>
              <li><code>401</code>: thiếu/sai/thu hồi/hết hạn khóa. <code>403</code>: khóa không có scope cần thiết. Lỗi của khóa đã nhận diện được ghi vào Audit log (tối đa một dòng mỗi phút cho mỗi loại lỗi).</li>
              <li>Chỉ dùng khóa ở máy chủ của bạn; không nhúng vào trình duyệt hoặc ứng dụng công khai.</li>
            </ul>
          </div>
        </Card>
      </div>

      <Modal open={creating} title="Tạo khóa API" onClose={() => setCreating(false)}
        footer={<><Button variant="secondary" onClick={() => setCreating(false)}>Hủy</Button><Button disabled={!name.trim() || scopes.length === 0} loading={create.isPending} onClick={() => create.mutate()}>Tạo khóa</Button></>}>
        <div className="space-y-3">
          <Field label="Tên khóa" hint="Để nhớ khóa dùng cho đâu, vd: Looker Studio."><input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></Field>
          <fieldset>
            <legend className="mb-1 text-xs font-medium text-ink-500">Phạm vi được phép đọc</legend>
            {(q.data?.scopes ?? []).map((s) => (
              <label key={s.scope} className="flex items-center gap-2 py-0.5 text-sm">
                <input type="checkbox" checked={scopes.includes(s.scope)} onChange={(e) => setScopes(e.target.checked ? [...scopes, s.scope] : scopes.filter((x) => x !== s.scope))} />
                <code className="text-xs">{s.scope}</code> <span className="text-ink-500">{s.label}</span>
              </label>
            ))}
          </fieldset>
          <Field label="Hết hạn"><select value={expiry} onChange={(e) => setExpiry(e.target.value)}>{EXPIRY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
          <ErrorBox error={create.error} />
        </div>
      </Modal>

      <Modal open={!!revoking} title="Thu hồi khóa API?" onClose={() => setRevoking(null)}
        footer={<><Button variant="secondary" onClick={() => setRevoking(null)}>Giữ lại</Button><Button variant="danger" loading={revoke.isPending} onClick={() => revoking && revoke.mutate(revoking.id)}>Thu hồi</Button></>}>
        <p className="text-sm">Khóa <strong>{revoking?.name}</strong> ({revoking?.display}) sẽ ngừng hoạt động ngay và không thể bật lại. Các hệ thống đang dùng khóa này sẽ nhận lỗi 401. Khóa vẫn hiện trong danh sách như lịch sử.</p>
        <ErrorBox error={revoke.error} />
      </Modal>
    </>
  )
}
