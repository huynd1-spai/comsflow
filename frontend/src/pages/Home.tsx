import clsx from 'clsx'
import { ArrowRight, ArrowUpRight, Clock, Lock, Search, Star } from 'lucide-react'
import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { MODULES, canOpen } from '../lib/apps'
import { session } from '../lib/api'
import { useAuth } from '../context/AuthContext'
import { Card, Empty, Notice, PageHeader } from '../components/ui'
import { CATEGORIES, categoryOf, timeLabel, usePinned, useRecent } from '../lib/hub'

const FLOW = ['Marketing / KOC', 'Đơn hàng đa kênh', 'Xuất kho / WMS', 'Hàng hoàn', 'Tài chính']

export default function Home() {
  const { workspace, me } = useAuth()
  const [sp, setSp] = useSearchParams()
  const { pinned, toggle } = usePinned()
  const { recent, touch } = useRecent()
  const view = sp.get('view') ?? ''
  const cat = sp.get('cat') ?? ''
  const q = sp.get('q') ?? ''
  /** Every module opens in its own tab; the new tab starts on the workspace selected here. */
  const launch = (id: string) => { session.workspace = workspace?.id ?? null; touch(id) }

  const setParam = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }) }

  const apps = useMemo(() => MODULES.filter((m) => {
    if (view === 'pinned' && !pinned.includes(m.id)) return false
    if (cat && categoryOf(m.id)?.id !== cat) return false
    const s = q.trim().toLowerCase()
    return !s || `${m.label} ${m.desc}`.toLowerCase().includes(s)
  }), [view, cat, q, pinned])

  const title = view === 'pinned' ? 'Phân hệ đã ghim' : view === 'all' ? 'Tất cả phân hệ' : 'Phân hệ'
  const firstName = (me?.full_name || '').trim().split(/\s+/).pop()
  const recentItems = recent.map((r) => ({ ...r, m: MODULES.find((x) => x.id === r.id) })).filter((r) => r.m).slice(0, 4)

  return (
    <div className="pb-6">
      <PageHeader title={`Xin chào${firstName ? `, ${firstName}` : ''}`} subtitle="Chọn phân hệ để mở ở tab mới. Các tab dùng chung đăng nhập và cùng một nguồn dữ liệu." />

      {workspace && !workspace.finance_access && (
        <div className="mb-4"><Notice tone="warning">Tài khoản chưa có quyền Owner/Admin trên workspace “{workspace.name}” nên chưa mở được phân hệ Tài chính.</Notice></div>
      )}

      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="scroll-thin flex max-w-full gap-0.5 self-start overflow-x-auto rounded-lg bg-ink-100 p-0.5" role="group" aria-label="Lọc theo danh mục">
          {[{ id: '', label: 'Tất cả', n: MODULES.length }, ...CATEGORIES.map((c) => ({ id: c.id, label: c.label, n: c.modules.length }))].map((f) => (
            <button key={f.id || 'all'} type="button" aria-pressed={cat === f.id} onClick={() => setParam('cat', f.id)}
              className={clsx('flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md px-3 text-[13px] font-medium transition', cat === f.id ? 'bg-white text-ink-900 shadow-sm' : 'text-ink-500 hover:text-ink-900')}>
              {f.label}<span className="text-[11px] text-ink-300">{f.n}</span>
            </button>
          ))}
        </div>
        <div className="relative lg:w-72">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-300" />
          <input type="search" value={q} onChange={(e) => setParam('q', e.target.value)} placeholder="Tìm tên phân hệ, chức năng…" aria-label="Tìm phân hệ" className="!pl-9" />
        </div>
      </div>

      <section aria-label={title}>
        <div className="mb-3 flex items-center justify-between gap-4">
          <h2 className="text-sm font-semibold text-ink-900">{title} <span className="font-normal text-ink-500">· {apps.length}</span></h2>
          {(view || cat || q) && <button type="button" className="text-xs font-semibold text-brand-700 hover:underline" onClick={() => setSp({}, { replace: true })}>Xóa bộ lọc</button>}
        </div>

        {apps.length === 0 ? (
          <Empty>
            <b className="mb-1 block text-ink-900">{view === 'pinned' ? 'Chưa ghim phân hệ nào' : 'Không tìm thấy phân hệ'}</b>
            {view === 'pinned' ? 'Bấm biểu tượng ngôi sao trên thẻ phân hệ để ghim vào đây.' : 'Thử đổi từ khóa hoặc danh mục.'}
          </Empty>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {apps.map((m) => {
              const c = categoryOf(m.id)
              const Icon = m.icon
              const ok = canOpen(m.id, workspace)
              const starred = pinned.includes(m.id)
              return (
                <div key={m.id} className={clsx('group flex flex-col rounded-xl border border-ink-100 bg-white p-4 shadow-sm transition', ok ? 'hover:border-brand-200 hover:shadow-md' : 'opacity-60')}>
                  <div className="flex items-start justify-between gap-3">
                    <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg" style={{ background: c?.bg, color: c?.tone }}><Icon className="h-5 w-5" strokeWidth={1.8} /></span>
                    <button type="button" onClick={() => toggle(m.id)} aria-pressed={starred} aria-label={starred ? 'Bỏ ghim' : 'Ghim phân hệ'} className={clsx('grid h-8 w-8 place-items-center rounded-lg transition', starred ? 'text-brand-500 hover:bg-brand-50' : 'text-ink-300 hover:bg-ink-100 hover:text-ink-700')}>
                      <Star className="h-4 w-4" fill={starred ? 'currentColor' : 'none'} />
                    </button>
                  </div>
                  <h3 className="mt-3 text-[15px] font-semibold leading-snug text-ink-900">{m.label}</h3>
                  <p className="mt-1 flex-1 text-[13px] leading-relaxed text-ink-500">{m.desc}</p>
                  <div className="mt-3 flex items-center justify-between gap-2 border-t border-ink-100 pt-3">
                    <span className="truncate text-[11px] text-ink-500">{c?.label}</span>
                    {ok ? (
                      <a href={m.to} target="_blank" rel="noopener" onClick={() => launch(m.id)} className="inline-flex shrink-0 items-center gap-1 text-[13px] font-semibold text-brand-700 hover:underline" aria-label={`Mở ${m.label} ở tab mới`}>Mở <ArrowUpRight className="h-4 w-4" /></a>
                    ) : (
                      <span className="inline-flex shrink-0 items-center gap-1.5 text-xs font-medium text-ink-500"><Lock className="h-3.5 w-3.5" />Cần quyền cao hơn</span>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      <div className="mt-5 grid gap-3 lg:grid-cols-[1.4fr_1fr]">
        <Card title={<span className="flex items-center gap-2"><Clock className="h-4 w-4 text-ink-300" />Truy cập gần đây</span>} actions={<span className="text-[11px] text-ink-500">Lưu trên thiết bị này</span>}>
          {!recentItems.length ? <p className="text-[13px] text-ink-500">Chưa có truy cập nào. Các phân hệ bạn mở sẽ hiện ở đây để quay lại nhanh.</p> : (
            <ul className="-my-2 divide-y divide-ink-100">
              {recentItems.map((r) => {
                const c = categoryOf(r.id)
                const I = r.m!.icon
                return (
                  <li key={r.id}>
                    <a href={r.m!.to} target="_blank" rel="noopener" onClick={() => launch(r.id)} className="flex items-center gap-3 py-2.5 hover:bg-ink-50/70">
                      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg" style={{ background: c?.bg, color: c?.tone }}><I className="h-4 w-4" /></span>
                      <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink-900">{r.m!.label}</span>
                      <span className="text-xs text-ink-500">{timeLabel(r.at)}</span>
                      <ArrowUpRight className="h-4 w-4 text-ink-300" />
                    </a>
                  </li>
                )
              })}
            </ul>
          )}
        </Card>
        <Card title="Luồng dữ liệu ERP">
          <div className="flex flex-wrap items-center gap-1.5">
            {FLOW.map((s, i) => (
              <span key={s} className="flex items-center gap-1.5">
                <span className="rounded-md border border-ink-100 bg-ink-50 px-2.5 py-1 text-xs font-medium text-ink-700">{s}</span>
                {i < FLOW.length - 1 && <ArrowRight className="h-3.5 w-3.5 text-ink-300" />}
              </span>
            ))}
          </div>
          <p className="mt-3 text-[13px] leading-relaxed text-ink-500">Master Data dùng chung cho mọi phân hệ; sổ tồn kho nhận nhập từ Sản xuất và Hàng hoàn; BI gom KPI và cảnh báo của tất cả.</p>
        </Card>
      </div>
    </div>
  )
}
