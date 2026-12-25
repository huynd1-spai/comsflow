// "Cài đặt": every setup page of the production workspace in one place, grouped by what it is about.
import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Card, PageHeader } from '../../components/ui'
import { MODULE_NAV } from '../../lib/modules'

const PAGES = MODULE_NAV.production.filter((n) => n.setting)
const GROUPS = [...new Set(PAGES.map((n) => n.setting!))]

export default function ProductionSettings() {
  return (
    <>
      <PageHeader title="Cài đặt sản xuất" subtitle="Dữ liệu nền, quy tắc tính, đối tác và kho lưu trữ." />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {GROUPS.map((group) => (
          <Card key={group} title={group} padded={false}>
            <ul className="divide-y divide-ink-100">
              {PAGES.filter((n) => n.setting === group).map((n) => {
                const I = n.icon
                return (
                  <li key={n.to}>
                    <Link to={n.to} className="flex min-h-16 items-center gap-3.5 px-4 py-3 transition hover:bg-subtle sm:px-5">
                      <span className="grid h-9 w-9 shrink-0 place-items-center rounded-[10px] bg-brand-50 text-brand-500"><I className="h-[18px] w-[18px]" strokeWidth={1.8} aria-hidden /></span>
                      <span className="min-w-0 flex-1"><b className="block font-semibold">{n.label}</b><span className="block text-[13px] text-ink-500">{n.hint}</span></span>
                      <ChevronRight className="h-[18px] w-[18px] shrink-0 text-ink-300" aria-hidden />
                    </Link>
                  </li>
                )
              })}
            </ul>
          </Card>
        ))}
      </div>
    </>
  )
}
