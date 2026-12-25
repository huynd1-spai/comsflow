import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Card, ErrorBox, Field, Notice, PageHeader, Spinner, problemOf } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { get, post, put } from '../../lib/api'

type Values = Record<string, string | number>
type AllSettings = Record<string, Values>

type FieldDef = { key: string; label: string; help: string } & (
  | { type: 'number'; unit: string; max?: number }
  | { type: 'select'; options: [string, string][] }
)

const TIKTOK: FieldDef[] = [
  { key: 'returnRate', label: 'Tỷ lệ hoàn dự phòng', type: 'number', unit: '%', max: 100, help: 'Phần GMV, khoản quyết toán và giá vốn được giả định sẽ bị hoàn. Ví dụ 5 nghĩa là trừ dự phòng 5%.' },
  { key: 'opsRate', label: 'Phí vận hành (TSP)', type: 'number', unit: '%', max: 100, help: 'Tỷ lệ phí vận hành tính trên GMV sau hoàn.' },
  { key: 'adsVat', label: 'VAT của ADS', type: 'number', unit: '%', max: 100, help: 'Cộng thêm vào ADS gốc để ra ADS thực chi. Để 0 nếu số ADS nhập vào đã gồm VAT.' },
  { key: 'adsTotal', label: 'Tổng ADS nhập tay', type: 'number', unit: '₫', help: 'Dùng khi nguồn ADS là "Nhập tay": tổng chi ADS của kỳ được chia cho các ngày.' },
  { key: 'allocation', label: 'Cách chia ADS cho các ngày', type: 'select', options: [['gmv', 'Theo GMV từng ngày'], ['equal', 'Chia đều mỗi ngày']], help: 'Áp dụng cho phần ADS không có số liệu theo ngày.' },
  { key: 'adsSource', label: 'Nguồn ADS', type: 'select', options: [['imported', 'Đã nhập (Video + LIVE)'], ['video', 'Chỉ Video / chiến dịch'], ['live', 'Chỉ LIVE'], ['manual', 'Nhập tay']], help: 'Chọn dữ liệu ADS nào được dùng để tính P&L TikTok.' },
  { key: 'taxPolicyScope', label: 'Phạm vi áp dụng thuế bổ sung', type: 'select', options: [['auto', 'Tự động theo ngày hiệu lực'], ['all', 'Áp dụng cho mọi ngày'], ['off', 'Tắt']], help: 'Khoản thuế giả định 0,5% trên phí nền tảng. "Tự động" chỉ áp từ ngày chính sách có hiệu lực.' },
  { key: 'feeVatMode', label: 'Cách hiểu VAT trong phí', type: 'select', options: [['included', 'Phí đã gồm VAT'], ['excluded', 'Phí chưa gồm VAT']], help: 'Quyết định cơ sở tính thuế bổ sung: đã gồm VAT thì chia 1,1 trước khi nhân 0,5%.' },
  { key: 'taxTreatment', label: 'Xử lý thuế bổ sung', type: 'select', options: [['settlement', 'Chỉ theo dõi, không trừ lợi nhuận'], ['reserve', 'Trừ vào lợi nhuận (dự phòng)']], help: '"Trừ" làm giảm lợi nhuận ngay; "Chỉ theo dõi" không đổi lợi nhuận gốc.' },
]

const SHOPEE: FieldDef[] = [
  { key: 'returnRate', label: 'Tỷ lệ hoàn dự phòng', type: 'number', unit: '%', max: 100, help: 'Phần doanh thu được giả định sẽ bị hoàn, trừ ra khỏi doanh thu sau hoàn.' },
  { key: 'agencyRate', label: 'Phí agency', type: 'number', unit: '%', max: 100, help: 'Tỷ lệ phí agency/đối tác. Để 0 nếu không dùng agency.' },
  { key: 'agencyBase', label: 'Cơ sở tính agency', type: 'select', options: [['net-sales', 'Doanh thu sau hoàn dự phòng'], ['post-fees', 'Doanh thu sau hoàn và sau phí sàn']], help: 'Agency tính trên doanh thu nào; "sau phí sàn" không bao giờ âm.' },
  { key: 'returnCostRecovery', label: 'Thu hồi giá vốn hàng hoàn', type: 'number', unit: '%', max: 100, help: '100 nghĩa là hàng hoàn nhập lại kho đủ, giá vốn hàng hoàn được trừ ngược 100%.' },
  { key: 'adsVatRate', label: 'VAT của ADS Shopee', type: 'number', unit: '%', max: 100, help: 'Cộng thêm vào ADS để ra ADS thực chi.' },
]

const SHARED: FieldDef[] = [
  { key: 'tiktokExpenseShare', label: 'Phần chi phí chung chia cho TikTok', type: 'number', unit: '%', max: 100, help: 'Chỉ áp cho khoản chi kiểu cũ "Tất cả kênh": TikTok nhận tỷ lệ này, Shopee nhận phần còn lại, Bán lẻ không nhận. Khoản chi mới nên đặt tỷ lệ riêng từng kênh.' },
]

const ROLES: [string, string, boolean][] = [
  ['admin', 'Admin (quản trị)', true], ['owner', 'Owner (chủ sở hữu)', true], ['manager', 'Manager', false], ['accountant', 'Accountant', false], ['viewer', 'Viewer', false],
]

export default function SettingsPage() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => get<AllSettings>('/settings') })
  return (
    <>
      <PageHeader title="Thiết lập" subtitle="Giả định tính P&L cho từng kênh và quản lý thành viên. Thay đổi áp dụng cho mọi báo cáo tính lại sau đó." />
      <div className="space-y-6">
        {q.isLoading && <Spinner />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {q.data && (
          <>
            <Group id="tiktok" title="TikTok Shop" fields={TIKTOK} values={q.data.tiktok} />
            <Group id="shopee" title="Shopee" fields={SHOPEE} values={q.data.shopee} />
            <Group id="shared" title="Chung" fields={SHARED} values={q.data.shared} />
          </>
        )}
        <Members />
      </div>
    </>
  )
}

function Group({ id, title, fields, values }: { id: string; title: string; fields: FieldDef[]; values: Values | undefined }) {
  const qc = useQueryClient()
  const toDraft = (v: Values | undefined): Record<string, string> => Object.fromEntries(fields.map((f) => [f.key, String(v?.[f.key] ?? '')]))
  const [draft, setDraft] = useState<Record<string, string>>(() => toDraft(values))
  const [saved, setSaved] = useState(false)
  const [problems, setProblems] = useState<string[]>([])

  const save = useMutation({
    mutationFn: () => {
      const body: Values = {}
      for (const f of fields) body[f.key] = f.type === 'number' ? Number(draft[f.key].replace(',', '.')) : draft[f.key]
      return put<Values>(`/settings/${id}`, body)
    },
    onSuccess: (v) => {
      setDraft(toDraft(v)); setSaved(true)
      for (const k of ['settings', 'overview', 'pnl', 'tiktok', 'shopee', 'alerts', 'reports']) void qc.invalidateQueries({ queryKey: [k] })
    },
  })

  function submit() {
    const errs: string[] = []
    for (const f of fields) {
      if (f.type !== 'number') continue
      const raw = draft[f.key].trim()
      const n = Number(raw.replace(',', '.'))
      if (raw === '' || Number.isNaN(n) || n < 0) errs.push(`${f.label}: nhập số không âm.`)
      else if (f.max != null && n > f.max) errs.push(`${f.label}: không vượt quá ${f.max}${f.unit}.`)
    }
    setProblems(errs)
    setSaved(false)
    if (!errs.length) {
      save.mutate()
    }
  }

  const dirty = fields.some((f) => draft[f.key] !== String(values?.[f.key] ?? ''))
  return (
    <Card title={title} actions={<Button size="sm" loading={save.isPending} disabled={!dirty && !problems.length} onClick={submit}>Lưu thiết lập</Button>}>
      <div className="space-y-4">
        {saved && !dirty && <Notice tone="success">Đã lưu thiết lập {title}. Các báo cáo đang mở sẽ tính lại theo giá trị mới.</Notice>}
        {problems.length > 0 && <Notice tone="danger"><ul className="list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul></Notice>}
        <ErrorBox error={save.error} />
        <div className="grid gap-4 sm:grid-cols-2">
          {fields.map((f) => (
            <Field error={problemOf(problems, `${f.label}:`)} key={f.key} label={f.type === 'number' ? `${f.label} (${f.unit})` : f.label} hint={f.help}>
              {f.type === 'number'
                ? <input inputMode="decimal" value={draft[f.key]} onChange={(e) => { setSaved(false); setDraft({ ...draft, [f.key]: e.target.value.replace(/[^0-9.,]/g, '') }) }} />
                : <select value={draft[f.key]} onChange={(e) => { setSaved(false); setDraft({ ...draft, [f.key]: e.target.value }) }}>{f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}
            </Field>
          ))}
        </div>
      </div>
    </Card>
  )
}

function Members() {
  const { workspace } = useAuth()
  const [email, setEmail] = useState('')
  const [role, setRole] = useState('admin')
  const add = useMutation({
    mutationFn: () => post(`/auth/workspaces/${workspace?.id}/members`, { email: email.trim(), role }),
    onSuccess: () => setEmail(''),
  })
  const canManage = workspace?.role === 'owner' || workspace?.role === 'admin'
  const chosen = ROLES.find((r) => r[0] === role)

  return (
    <Card title="Thành viên">
      <div className="space-y-4">
        <Notice tone="info">
          Chỉ <strong>Owner</strong> và <strong>Admin</strong> được dùng module Tài chính (mọi dữ liệu và thiết lập trong trang này). Manager, Accountant và Viewer có thể là thành viên của workspace nhưng không xem được tài chính. Người được thêm phải có sẵn tài khoản ComsFlow; nếu chưa, hãy nhờ họ đăng ký trước.
        </Notice>
        {workspace && <p className="text-sm text-ink-700">Workspace hiện tại: <strong>{workspace.name}</strong> (vai trò của bạn: {workspace.role}).</p>}
        {!canManage && workspace && <Notice tone="warning">Chỉ Owner/Admin mới thêm hoặc đổi vai trò thành viên.</Notice>}
        <form className="grid gap-3 sm:grid-cols-[1fr_14rem_auto] sm:items-end" onSubmit={(e) => { e.preventDefault(); if (email.trim() && workspace) { add.reset(); add.mutate() } }}>
          <Field label="Email thành viên"><input type="email" required value={email} onChange={(e) => { add.reset(); setEmail(e.target.value) }} autoComplete="off" /></Field>
          <Field label="Vai trò"><select value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
          <Button type="submit" loading={add.isPending} disabled={!workspace || !email.trim()}>Thêm / đổi vai trò</Button>
        </form>
        {chosen && !chosen[2] && <p className="text-xs text-amber-800">Vai trò này không có quyền dùng module Tài chính.</p>}
        <p className="text-xs text-ink-500">Nếu email đã là thành viên, vai trò của họ sẽ được cập nhật.</p>
        <ErrorBox error={add.error} />
        {add.isSuccess && <Notice tone="success">Đã cập nhật thành viên.</Notice>}
      </div>
    </Card>
  )
}
