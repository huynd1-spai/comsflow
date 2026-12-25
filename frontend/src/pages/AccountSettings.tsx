import { LogOut } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { PAGE_SIZES, usePageSize } from '../lib/prefs'
import { canOpen, moduleOfPath } from '../lib/apps'
import { TIME_ZONE, fmtStamp } from '../lib/format'
import { ROLE_LABEL, initialOf } from '../components/shell/account'
import { Badge, Button, Card, Field, PageHeader, Table, Td, toast } from '../components/ui'

const ADMIN_LINKS = [
  { to: '/master/accounts', label: 'Tài khoản & phân quyền', desc: 'Thêm thành viên, đổi vai trò.' },
  { to: '/master/config', label: 'Giá vốn & cấu hình', desc: 'Cấu hình dùng chung của danh mục.' },
  { to: '/finance/settings', label: 'Thiết lập tài chính', desc: 'Tham số tính lãi lỗ.' },
  { to: '/production/permissions', label: 'Phân quyền sản xuất', desc: 'Quyền ghi và duyệt QC theo người.' },
  { to: '/returns/config', label: 'Cấu hình hàng hoàn', desc: 'Danh mục tình trạng khi kiểm đếm.' },
]

/** Basic settings: who is signed in, which workspace this tab uses, and display preferences of this device. */
export default function AccountSettings() {
  const { me, workspace, selectWorkspace, logout } = useAuth()
  const [pageSize, setPageSize] = usePageSize()
  const links = ADMIN_LINKS.filter((l) => canOpen(moduleOfPath(l.to), workspace))

  return (
    <>
      <PageHeader title="Cài đặt" subtitle="Tài khoản đang đăng nhập và cách hiển thị trên thiết bị này." />
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Tài khoản">
          <div className="flex items-center gap-4">
            <span className="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-brand-100 text-xl font-bold text-brand-800" aria-hidden>{initialOf(me)}</span>
            <dl className="min-w-0">
              <dt className="sr-only">Họ tên</dt><dd className="truncate text-base font-semibold text-ink-900">{me?.full_name || 'Chưa đặt tên'}</dd>
              <dt className="sr-only">Email</dt><dd className="truncate text-sm text-ink-500">{me?.email}</dd>
            </dl>
          </div>
          <p className="mt-4 text-[13px] text-ink-500">Đổi tên, email hoặc mật khẩu chưa làm được trên giao diện. Hãy liên hệ quản trị viên.</p>
          <div className="mt-4 border-t border-ink-100 pt-4">
            <Button type="button" variant="secondary" onClick={logout}><LogOut className="h-4 w-4" />Đăng xuất khỏi mọi tab</Button>
          </div>
        </Card>

        <Card title="Hiển thị" description="Lưu trên thiết bị này, áp dụng ngay.">
          <div className="space-y-6">
            <Field label="Số dòng mỗi trang trong bảng">
              <select value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); toast.success(`Các bảng sẽ hiện ${e.target.value} dòng mỗi trang trên thiết bị này.`) }}>
                {PAGE_SIZES.map((n) => <option key={n} value={n}>{n} dòng</option>)}
              </select>
            </Field>
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
              <dt className="text-ink-500">Ngôn ngữ</dt><dd className="font-medium">Tiếng Việt</dd>
              <dt className="text-ink-500">Múi giờ nghiệp vụ</dt><dd className="font-medium">{TIME_ZONE}</dd>
              <dt className="text-ink-500">Giờ hiện tại</dt><dd className="num font-medium">{fmtStamp(new Date().toISOString())}</dd>
              <dt className="text-ink-500">Định dạng số</dt><dd className="num font-medium">1.234.567</dd>
            </dl>
          </div>
        </Card>

        <Card title="Workspace và vai trò" padded={false} className="xl:col-span-2">
          <Table head={[{ label: 'Workspace' }, { label: 'Vai trò' }, { label: 'Tab này' }]}>
            {(me?.workspaces ?? []).map((w) => (
              <tr key={w.id}>
                <Td className="font-medium">{w.name}</Td>
                <Td>{ROLE_LABEL[w.role] ?? w.role}</Td>
                <Td>{w.id === workspace?.id ? <Badge tone="green">Đang dùng</Badge> : <Button type="button" size="sm" variant="secondary" onClick={() => { selectWorkspace(w.id); toast.success(`Tab này đã chuyển sang workspace ${w.name}.`) }}>Chuyển sang</Button>}</Td>
              </tr>
            ))}
          </Table>
        </Card>

        {links.length > 0 && (
          <Card title="Cấu hình theo phân hệ" className="xl:col-span-2">
            <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {links.map((l) => (
                <li key={l.to}><Link to={l.to} className="block h-full rounded-lg border border-ink-100 p-4 transition hover:border-brand-500 hover:bg-brand-50"><b className="block text-sm text-ink-900">{l.label}</b><span className="text-[13px] text-ink-500">{l.desc}</span></Link></li>
              ))}
            </ul>
          </Card>
        )}
      </div>
    </>
  )
}
