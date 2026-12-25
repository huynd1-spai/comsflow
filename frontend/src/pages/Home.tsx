import clsx from 'clsx'
import { LayoutGrid } from 'lucide-react'
import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { MODULES } from '../lib/apps'
import { useAuth } from '../context/AuthContext'
import { ModuleGrid } from '../components/module-grid'
import { OrdersOverviewDashboard } from '../components/overview-orders'
import { AlertPanel } from '../components/overview-alerts'
import { Button, Empty, Notice, PageHeader, SearchInput, buttonClass } from '../components/ui'
import { CATEGORIES, categoryOf, usePinned } from '../lib/hub'

export default function Home() {
  const [sp] = useSearchParams()
  const view = sp.get('view') ?? ''
  return view === 'all' || view === 'pinned' ? <Launcher pinnedOnly={view === 'pinned'} /> : <Dashboard />
}

function Dashboard() {
  const { workspace, me } = useAuth()
  const firstName = (me?.full_name || '').trim().split(/\s+/).pop()
  const greeting = `Xin chào${firstName ? `, ${firstName}` : ''}.`
  return (
    <>
      {workspace?.can.orders_read ? <OrdersOverviewDashboard greeting={greeting} /> : (
        <>
          <PageHeader title="Dashboard tổng quan" subtitle={`${greeting} Vai trò của bạn chưa xem được số liệu đơn hàng, hãy mở phân hệ được cấp quyền bên dưới.`} />
          <AlertPanel />
        </>
      )}
      <section aria-labelledby="home-modules" className="mt-6">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 id="home-modules" className="text-lg font-semibold text-ink-900">Phân hệ</h2>
          <Link to="/?view=all" className={buttonClass('secondary', 'sm')}><LayoutGrid className="h-4 w-4" aria-hidden />Tìm và lọc phân hệ</Link>
        </div>
        <ModuleGrid modules={MODULES} />
      </section>
    </>
  )
}

function Launcher({ pinnedOnly }: { pinnedOnly: boolean }) {
  const { workspace } = useAuth()
  const [sp, setSp] = useSearchParams()
  const { pinned } = usePinned()
  const cat = sp.get('cat') ?? ''
  const q = sp.get('q') ?? ''
  const setParam = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }) }
  const apps = useMemo(() => MODULES.filter((m) => {
    if (pinnedOnly && !pinned.includes(m.id)) return false
    if (cat && categoryOf(m.id)?.id !== cat) return false
    const s = q.trim().toLowerCase()
    return !s || `${m.label} ${m.desc}`.toLowerCase().includes(s)
  }), [pinnedOnly, cat, q, pinned])

  return (
    <>
      <PageHeader title={pinnedOnly ? 'Phân hệ đã ghim' : 'Tất cả phân hệ'} subtitle="Mỗi phân hệ mở ở một tab mới. Các tab dùng chung đăng nhập và cùng một nguồn dữ liệu."
        filters={(
          <>
            <div className="scroll-thin flex max-w-full gap-1 overflow-x-auto rounded-lg bg-muted p-1" role="group" aria-label="Lọc theo nhóm nghiệp vụ">
              {[{ id: '', label: 'Tất cả' }, ...CATEGORIES].map((f) => (
                <button key={f.id || 'all'} type="button" aria-pressed={cat === f.id} onClick={() => setParam('cat', f.id)}
                  className={clsx('min-h-8 whitespace-nowrap rounded-md px-3 text-[13px] font-medium transition', cat === f.id ? 'bg-white text-brand-700 shadow-sm' : 'text-ink-700 hover:text-ink-900')}>{f.label}</button>
              ))}
            </div>
            <SearchInput value={q} onChange={(v) => setParam('q', v)} label="Tìm phân hệ" placeholder="VD: kho, tài chính…" className="w-full sm:ml-auto sm:w-72" />
          </>
        )} />
      {workspace && !workspace.finance_access && <div className="mb-4"><Notice tone="warning">Tài khoản chưa có quyền Owner/Admin trên workspace “{workspace.name}” nên chưa mở được phân hệ Tài chính.</Notice></div>}
      {apps.length ? <ModuleGrid modules={apps} /> : (
        <Empty title={pinnedOnly && !pinned.length ? 'Chưa ghim phân hệ nào' : 'Không tìm thấy phân hệ'}
          action={cat || q ? <Button type="button" variant="secondary" onClick={() => setSp(pinnedOnly ? { view: 'pinned' } : { view: 'all' }, { replace: true })}>Xóa bộ lọc</Button> : <Link to="/?view=all" className={buttonClass('secondary')}>Xem tất cả phân hệ</Link>}>
          {pinnedOnly && !pinned.length ? 'Bấm ngôi sao trên thẻ phân hệ để ghim vào đây.' : 'Thử đổi từ khóa hoặc nhóm nghiệp vụ.'}
        </Empty>
      )}
    </>
  )
}
