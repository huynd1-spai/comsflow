import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Settings2, Target } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { ModuleChips, ProgressBar, RagBadge } from '../../components/bi-parts'
import { DIRECTION_LABEL, currentMonth, fmtKpi, type DeptScore, type Scorecard } from '../../components/bi-model'
import { TargetsEditor, ThresholdsModal } from '../../components/bi-targets'
import { useAuth } from '../../context/AuthContext'
import { get } from '../../lib/api'
import { useKept } from '../../lib/kept'

const pct = (v: number | null | undefined) => (v == null ? '—' : `${v.toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`)

function Department({ dep }: { dep: DeptScore }) {
  const [open, setOpen] = useState<string | null>(null)
  return (
    <Card
      title={<span className="flex flex-wrap items-center gap-2">{dep.department}<RagBadge status={dep.status} /></span>}
      actions={<span className="text-sm text-ink-500">Điểm phòng ban: <strong className="num text-ink-900">{pct(dep.score)}</strong>{dep.missing > 0 && ` · ${dep.missing} chỉ số chưa có dữ liệu`}</span>}
      padded={false}
    >
      <p className="border-b border-ink-100 px-4 py-2 text-xs text-ink-500">{dep.explain}</p>
      <Table head={[{ label: 'Chỉ số' }, { label: 'Mục tiêu' }, { label: 'Thực tế', right: true }, { label: '% đạt' }, { label: 'Trọng số', right: true }, { label: 'Phụ trách' }, { label: 'Giải thích' }]}>
        {dep.items.map((i) => (
          <Fragment key={i.id}>
            <tr>
              <Td className="min-w-[10rem]">
                <div className="font-medium">{i.label}</div>
                <div className="text-xs text-ink-500">{DIRECTION_LABEL[i.direction]}</div>
              </Td>
              <Td className="whitespace-nowrap">{i.target_text}</Td>
              <Td right>{i.actual == null ? <span className="text-ink-500">Chưa có dữ liệu</span> : fmtKpi(i.actual, i.unit)}</Td>
              <Td>
                <div className="flex items-center gap-2">
                  <ProgressBar value={i.attainment} status={i.status} />
                  <span className="num w-14 text-right">{pct(i.attainment)}</span>
                  <RagBadge status={i.status} />
                </div>
              </Td>
              <Td right>{i.weight}</Td>
              <Td>{i.owner_name ?? '—'}</Td>
              <Td>
                <button className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline" aria-expanded={open === i.id} onClick={() => setOpen(open === i.id ? null : i.id)}>
                  {open === i.id ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}Cách tính
                </button>
              </Td>
            </tr>
            {open === i.id && (
              <tr className="bg-ink-50"><td colSpan={7} className="px-4 py-2 text-sm text-ink-700">{i.explain}{i.note && <span className="block text-xs text-ink-500">Ghi chú: {i.note}</span>}</td></tr>
            )}
          </Fragment>
        ))}
      </Table>
    </Card>
  )
}

export default function BiKpi() {
  const { workspace } = useAuth()
  const canWrite = !!workspace?.can.modules.bi.write
  const [month, setMonth] = useKept('BiKpi.month', currentMonth())
  const [editing, setEditing] = useState(false)
  const [settings, setSettings] = useState(false)
  const q = useQuery({ queryKey: ['bi', 'scorecard', month], queryFn: () => get<Scorecard>('/bi/kpi', { month }) })
  const s = q.data

  return (
    <>
      <PageHeader
        title="KPI theo phòng ban"
        subtitle="So sánh số liệu thực tế của từng phòng ban với mục tiêu tháng; mọi con số đều có giải thích cách tính."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm text-ink-700">Tháng
              <input type="month" className="!w-auto" value={month} max="2100-12" onChange={(e) => e.target.value && setMonth(e.target.value)} />
            </label>
            {canWrite && <Button variant="secondary" onClick={() => setSettings(true)}><Settings2 className="h-4 w-4" />Ngưỡng màu</Button>}
            {canWrite && <Button onClick={() => setEditing(true)}><Target className="h-4 w-4" />Đặt mục tiêu</Button>}
          </>
        }
      />
      <div className="space-y-6">
        {!canWrite && <Notice tone="info">Bạn chỉ có quyền xem. Owner/Admin mới được đặt mục tiêu và đổi ngưỡng màu.</Notice>}
        {q.isLoading && <Spinner label="Đang tính điểm KPI…" />}
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
        {s && (
          <>
            {s.partial && <Notice tone="warning">Tháng {s.month} chưa kết thúc: số thực tế tính đến hôm nay nên % đạt chỉ là tạm tính.</Notice>}
            <Card title="Điểm tổng hợp toàn công ty" actions={<RagBadge status={s.overall.status} />}>
              <div className="flex flex-wrap items-baseline gap-3">
                <span className="num text-3xl font-bold">{pct(s.overall.score)}</span>
                <span className="text-sm text-ink-500">{s.overall.scored} chỉ số có dữ liệu · {s.overall.missing} chưa có dữ liệu</span>
              </div>
              <p className="mt-2 text-xs text-ink-500">{s.overall.explain}</p>
              <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-ink-500">{s.notes.map((n) => <li key={n}>{n}</li>)}</ul>
              {s.hidden_targets > 0 && <p className="mt-2 text-xs text-ink-500">{s.hidden_targets} mục tiêu về tài chính được ẩn vì tài khoản của bạn không có quyền Tài chính.</p>}
            </Card>
            {s.departments.length === 0 ? (
              <Empty>Chưa có mục tiêu cho tháng {s.month}. {canWrite ? 'Bấm “Đặt mục tiêu” để bắt đầu hoặc sao chép từ tháng trước.' : 'Hãy nhờ Owner/Admin đặt mục tiêu.'}</Empty>
            ) : s.departments.map((d) => <Department key={d.department} dep={d} />)}
            <Card title="Nguồn dữ liệu"><ModuleChips modules={s.modules} /></Card>
            <TargetsEditor open={editing} month={month} onClose={() => setEditing(false)} />
            <ThresholdsModal open={settings} onClose={() => setSettings(false)} current={s.thresholds} />
          </>
        )}
      </div>
    </>
  )
}
