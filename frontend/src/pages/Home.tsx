import clsx from 'clsx'
import { ArrowRight, ArrowUpRight, Clock, Layers, Lock, Search, Star } from 'lucide-react'
import { useMemo, useRef } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { MODULES, canOpen } from '../lib/apps'
import { session } from '../lib/api'
import { useAuth } from '../context/AuthContext'
import { CATEGORIES, categoryOf, timeLabel, usePinned, useRecent } from '../lib/hub'
import wordmark from '../assets/comsflow-mark.png'

const FLOW = ['Marketing / KOC', 'Đơn hàng đa kênh', 'Xuất kho / WMS', 'Hàng hoàn', 'Tài chính']

export default function Home() {
  const { workspace, me } = useAuth()
  const [sp, setSp] = useSearchParams()
  const { pinned, toggle } = usePinned()
  const { recent, touch } = useRecent()
  const searchRef = useRef<HTMLInputElement>(null)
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

  const title = view === 'pinned' ? 'Phân hệ đã ghim' : view === 'all' ? 'Tất cả phân hệ' : 'Danh mục phân hệ'
  const firstName = (me?.full_name || '').trim().split(/\s+/).pop()

  return (
    <div className="pb-8">
      <div className="mb-6 flex items-start justify-between gap-4">
        <div>
          <p className="mb-2 text-[10px] font-extrabold uppercase tracking-[0.2em] text-brand-500">COMS-FLOW Workspace</p>
          <h1 className="text-[26px] font-extrabold leading-tight tracking-tight text-ink-900 sm:text-[28px]">Xin chào{firstName ? `, ${firstName}` : ''}, mừng bạn quay lại 👋</h1>
          <p className="mt-1.5 text-[13px] text-ink-500">Truy cập mọi phân hệ điều hành và quản lý của COMS-FLOW ERP.</p>
        </div>
      </div>

      {workspace && !workspace.finance_access && (
        <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          Tài khoản chưa có quyền Owner/Admin trên workspace “{workspace.name}” nên chưa mở được phân hệ Tài chính.
        </div>
      )}

      <section className="relative flex min-h-[200px] items-center justify-between overflow-hidden rounded-3xl bg-gradient-to-br from-[#d85e0a] via-[#ed760d] to-[#f29b3a] px-6 py-8 text-white shadow-[0_17px_31px_rgba(203,96,20,0.15)] sm:px-10">
        <div className="pointer-events-none absolute -right-16 -top-32 h-[435px] w-[435px] rounded-full border border-white/15 shadow-[0_0_0_43px_rgba(255,255,255,0.035),0_0_0_90px_rgba(255,255,255,0.025),0_0_0_144px_rgba(255,255,255,0.019)]" />
        <div className="relative z-10 max-w-[560px]">
          <span className="inline-flex items-center gap-2 text-[11px] font-bold tracking-[0.13em] text-[#fff4e9]"><span className="h-1.5 w-1.5 rounded-full bg-white shadow-[0_0_0_4px_rgba(255,255,255,0.13)]" />NỀN TẢNG QUẢN TRỊ TẬP TRUNG</span>
          <h2 className="mb-3 mt-4 text-[26px] font-extrabold leading-tight tracking-tight sm:text-[31px]">Một hệ thống.<br />Mọi nghiệp vụ COMS-FLOW.</h2>
          <p className="mb-5 max-w-[440px] text-[13px] leading-relaxed text-[#fff7ef]">Vận hành kho, xử lý hoàn hủy, tài chính, KOC và sản xuất — dùng chung Master Data, sổ tồn kho và báo cáo.</p>
          <Link to="/?view=all" className="inline-flex items-center gap-2 rounded-[11px] bg-white px-4 py-2.5 text-xs font-extrabold text-[#b64a00] shadow-[0_8px_20px_rgba(6,19,42,0.18)] hover:bg-[#fff4e9]">Khám phá phân hệ <ArrowRight className="h-4 w-4" /></Link>
        </div>
        <div className="relative z-10 mr-4 hidden h-[170px] w-[190px] shrink-0 sm:block">
          <div className="absolute left-3 top-1 h-[150px] w-[150px] -rotate-[16deg] rounded-[34px] border border-[#ffe1c1]/45 bg-gradient-to-br from-[#ffe9ce]/65 to-[#ffca98]/10 shadow-[inset_0_1px_#ffffff58,0_18px_35px_#a4491a55]" />
          <div className="absolute left-12 top-5 h-[124px] w-[124px] rotate-[14deg] rounded-[30px] bg-gradient-to-br from-[#ffdfa6]/50 to-white/10 shadow-[inset_0_2px_#ffffff3b,0_15px_30px_#a4491a55]" />
          <div className="absolute left-[58px] top-[46px] grid h-[78px] w-[78px] rotate-[7deg] place-items-center rounded-[22px] border border-white/75 bg-[#fffaf5] shadow-[0_12px_30px_#96430e50]"><img src={wordmark} alt="" className="h-[62px] w-[52px] -rotate-[7deg] object-contain" /></div>
        </div>
      </section>

      <section className="mb-9 mt-5 grid grid-cols-3 gap-3 sm:gap-4">
        {[
          { n: MODULES.length, l: 'Phân hệ trong ERP', i: Layers },
          { n: CATEGORIES.length, l: 'Nhóm chức năng', i: Search },
          { n: pinned.filter((id) => MODULES.some((m) => m.id === id)).length, l: 'Phân hệ đã ghim', i: Star },
        ].map(({ n, l, i: I }) => (
          <div key={l} className="flex flex-col gap-2 rounded-[17px] border border-ink-100 bg-white p-3.5 shadow-sm sm:flex-row sm:items-center sm:gap-3.5 sm:px-5 sm:py-4">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-[11px] bg-[#fff1e4] text-brand-500 sm:h-11 sm:w-11 sm:rounded-[13px]"><I className="h-5 w-5" /></span>
            <div><div className="text-xl font-extrabold leading-none tracking-tight text-ink-900 sm:text-[23px]">{String(n).padStart(2, '0')}</div><div className="mt-1 text-[11px] font-semibold text-[#8a94a9]">{l}</div></div>
          </div>
        ))}
      </section>

      <section>
        <div className="mb-4 flex items-end justify-between gap-4">
          <div><h3 className="text-[19px] font-extrabold tracking-tight text-ink-900">{title}</h3><p className="mt-1 text-xs text-[#8c96a9]">Chọn phân hệ bạn cần để bắt đầu làm việc.</p></div>
          {(view || cat || q) && <button className="text-xs font-bold text-brand-500 hover:text-brand-700" onClick={() => setSp({}, { replace: true })}>Xóa bộ lọc</button>}
        </div>
        <div className="mb-5 flex flex-col gap-3 xl:flex-row xl:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-4 top-1/2 h-[19px] w-[19px] -translate-y-1/2 text-[#98a3b6]" />
            <input ref={searchRef} type="search" value={q} onChange={(e) => setParam('q', e.target.value)} placeholder="Tìm tên phân hệ, chức năng…" aria-label="Tìm phân hệ" className="!h-[47px] !rounded-xl !pl-[46px] !pr-4" />
          </div>
          <div className="scroll-thin flex gap-1.5 overflow-x-auto pb-0.5">
            {[{ id: '', label: 'Tất cả', n: MODULES.length }, ...CATEGORIES.map((c) => ({ id: c.id, label: c.label, n: c.modules.length }))].map((f) => (
              <button key={f.id || 'all'} onClick={() => setParam('cat', f.id)} className={clsx('flex h-[45px] items-center gap-2 whitespace-nowrap rounded-[11px] border px-3.5 text-xs font-bold transition', cat === f.id ? 'border-[#edb58c] bg-[#fff1e5] text-[#bd5104]' : 'border-ink-100 bg-white text-[#78859c] hover:border-[#f0bf9a]')}>
                {f.label}<span className="text-[10px] opacity-80">{f.n}</span>
              </button>
            ))}
          </div>
        </div>

        {apps.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-[#e6dcd2] bg-white px-4 py-12 text-center text-[#8f9ab0]">
            <h3 className="mb-1 text-base font-bold text-ink-800">{view === 'pinned' ? 'Chưa ghim phân hệ nào' : 'Không tìm thấy phân hệ'}</h3>
            <p className="text-xs">{view === 'pinned' ? 'Bấm biểu tượng ngôi sao trên thẻ phân hệ để ghim vào đây.' : 'Thử đổi từ khóa hoặc danh mục.'}</p>
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {apps.map((m) => {
              const c = categoryOf(m.id)
              const Icon = m.icon
              const ok = canOpen(m.id, workspace)
              const starred = pinned.includes(m.id)
              return (
                <div key={m.id} className={clsx('group flex min-h-[220px] flex-col rounded-[20px] border border-ink-100 bg-white p-5 shadow-sm transition', ok ? 'hover:-translate-y-0.5 hover:border-[#f0bf9a] hover:shadow-md' : 'opacity-70')}>
                  <div className="flex items-start justify-between gap-3">
                    <span className="grid h-[54px] w-[54px] shrink-0 place-items-center rounded-2xl" style={{ background: c?.bg, color: c?.tone }}><Icon className="h-7 w-7" strokeWidth={1.7} /></span>
                    <button onClick={() => toggle(m.id)} aria-pressed={starred} aria-label={starred ? 'Bỏ ghim' : 'Ghim phân hệ'} className={clsx('grid h-[33px] w-[33px] place-items-center rounded-[9px] transition', starred ? 'bg-[#fff1e6] text-brand-500' : 'bg-[#f7f6f4] text-[#aab4c5] hover:bg-[#fff7e8] hover:text-[#f0ad44]')}>
                      <Star className="h-[17px] w-[17px]" fill={starred ? 'currentColor' : 'none'} fillOpacity={starred ? 0.25 : 0} />
                    </button>
                  </div>
                  <div className="mt-[18px] text-[10px] font-extrabold uppercase tracking-[0.12em] text-[#8692a7]">{c?.label}</div>
                  <h4 className="mb-1.5 mt-1.5 text-base font-extrabold leading-snug tracking-tight text-ink-900">{m.label}</h4>
                  <p className="mb-4 flex-1 text-xs leading-relaxed text-[#7d899d]">{m.desc}</p>
                  <div className="flex items-center justify-between border-t border-[#f1ede9] pt-3.5">
                    {ok ? (
                      <a href={m.to} target="_blank" rel="noopener" onClick={() => launch(m.id)} className="inline-flex items-center gap-1.5 text-xs font-extrabold text-brand-500 hover:text-brand-700">Mở ở tab mới <ArrowUpRight className="h-4 w-4" /></a>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 text-xs font-bold text-ink-300"><Lock className="h-3.5 w-3.5" />Cần quyền cao hơn</span>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      <section className="mt-8 grid gap-5 lg:grid-cols-[1.5fr_1fr]">
        <div className="rounded-[19px] border border-ink-100 bg-white px-6 py-5 shadow-sm">
          <div className="mb-3.5 flex items-center justify-between"><div className="flex items-center gap-2 text-sm font-extrabold text-ink-800"><Clock className="h-[17px] w-[17px] text-brand-500" />Truy cập gần đây</div><span className="text-[11px] text-[#9aa5b7]">Lưu trên thiết bị này</span></div>
          {(() => {
            const items = recent.map((r) => ({ ...r, m: MODULES.find((x) => x.id === r.id) })).filter((r) => r.m).slice(0, 4)
            if (!items.length) return <p className="py-4 text-xs leading-relaxed text-[#99a4b7]">Chưa có truy cập nào. Các phân hệ bạn mở sẽ hiện ở đây để quay lại nhanh.</p>
            return items.map((r) => {
              const c = categoryOf(r.id)
              const I = r.m!.icon
              return (
                <a key={r.id} href={r.m!.to} target="_blank" rel="noopener" onClick={() => launch(r.id)} className="flex items-center gap-3 rounded-[9px] border-t border-[#f0eeea] px-1 py-2.5 first:border-t-0 hover:bg-[#fffaf5]">
                  <span className="grid h-9 w-9 shrink-0 place-items-center rounded-[10px]" style={{ background: c?.bg, color: c?.tone }}><I className="h-[18px] w-[18px]" /></span>
                  <div className="min-w-0 flex-1"><div className="truncate text-xs font-bold text-ink-800">{r.m!.label}</div><div className="text-[11px] text-[#99a3b5]">{timeLabel(r.at)}</div></div>
                  <ArrowUpRight className="h-4 w-4 text-brand-500" />
                </a>
              )
            })
          })()}
        </div>
        <div className="rounded-[19px] border border-ink-100 bg-white px-6 py-5 shadow-sm">
          <div className="mb-3 text-sm font-extrabold text-ink-800">Luồng dữ liệu ERP</div>
          <div className="flex flex-wrap items-center gap-1.5">
            {FLOW.map((s, i) => (
              <span key={s} className="flex items-center gap-1.5">
                <span className={clsx('rounded-full px-2.5 py-1 text-[11px] font-bold', s === 'Tài chính' ? 'bg-brand-100 text-brand-700' : 'bg-[#f4f2ef] text-ink-700')}>{s}</span>
                {i < FLOW.length - 1 && <ArrowRight className="h-3.5 w-3.5 text-ink-300" />}
              </span>
            ))}
          </div>
          <p className="mt-3 text-xs leading-relaxed text-[#8792a6]">Master Data dùng chung cho mọi phân hệ; sổ tồn kho nhận nhập từ Sản xuất và Hàng hoàn; BI gom KPI và cảnh báo của tất cả.</p>
        </div>
      </section>
    </div>
  )
}
