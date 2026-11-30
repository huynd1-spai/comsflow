// "Công thức gối": the settings behind the suggestion (a sub-setting, not a main module). Every save is a new version.
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { ForecastTable, Policy } from '../../components/production-model'
import { useCapabilities, useRefresh } from '../../components/production-quality-parts'
import { Badge, Button, Card, ErrorBox, Field, Notice, PageHeader, Spinner } from '../../components/ui'
import { api, get } from '../../lib/api'
import { fmtDate } from '../../lib/format'

export default function ProductionFormula() {
  const q = useQuery({ queryKey: ['production', 'forecast'], queryFn: () => get<ForecastTable>('/production/forecast') })
  return (
    <>
      <PageHeader title="Công thức đề xuất gối" subtitle="Dùng chung cho trang Đề xuất gối. Đề xuất chỉ điền sẵn form lệnh, không tự tạo lệnh." />
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.isLoading && <Spinner />}
      {q.data && <Editor key={q.data.policy.version} table={q.data} />}
    </>
  )
}

function Editor({ table }: { table: ForecastTable }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const [p, setP] = useState<Policy>(table.policy)
  const save = useMutation({ meta: { success: 'Đã lưu công thức gối hàng.' }, mutationFn: () => api<Policy>('PUT', '/production/policy', { body: p }), onSuccess: refresh })
  const editable = can('plan')
  const fields: [('target_days' | 'lead_days' | 'safe_days' | 'moq' | 'round_to'), string, number, number][] = [
    ['target_days', 'Ngày tồn mục tiêu', 1, 45], ['lead_days', 'Ngày chờ xưởng (lead time)', 0, 30], ['safe_days', 'Ngày tồn an toàn', 0, 20], ['moq', 'MOQ (số tối thiểu mỗi lần đặt)', 1, 100000], ['round_to', 'Bội số lô', 1, 1000]]
  const five = table.five_day
  return (
    <div className="space-y-6">
      <Card title={`Công thức · bản ${table.policy.version || 'mặc định'}`}>
        <div className="space-y-1 text-sm">
          <p><b>SL cần = max(0, nhịp bán × ngày phủ − tồn khả dụng − hàng chờ hợp lệ)</b></p>
          <p>Ngày phủ = mục tiêu + an toàn (+ lead time nếu bật). Nhu cầu 0 thì không gối; nhu cầu &gt; 0 thì nâng tới MOQ rồi làm tròn lên theo bội số lô.</p>
          <p>Hàng chờ hợp lệ: phần chưa giao của lệnh đã xác nhận (hoặc lệnh cũ đang chạy) có ngày hẹn từ hôm nay đến hết ngày phủ. Quá hẹn, chưa hẹn, Nháp, Tạm dừng, đã hủy hay đã chốt: không trừ.</p>
          <p>Chưa nhập tồn: không coi là 0, cần kiểm tra. "Mở bán": dùng SL test. "Giảm sút" / "Xả kho": không gối.</p>
        </div>
      </Card>
      <Card title="Tham số">
        <fieldset disabled={!editable} className="space-y-3">
          <div className="grid gap-4 sm:grid-cols-3">{fields.map(([k, label, min, max]) => <Field key={k} label={`${label} (${min}–${max})`}><input type="number" min={min} max={max} value={p[k]} onChange={(e) => setP({ ...p, [k]: Number(e.target.value) })} /></Field>)}
            <Field label="Nhịp bán"><select value={p.window_days} onChange={(e) => setP({ ...p, window_days: Number(e.target.value) })}><option value={2}>2 ngày đủ gần nhất (mặc định)</option><option value={5}>5 ngày đủ dữ liệu</option></select></Field>
          </div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={p.include_lead} onChange={(e) => setP({ ...p, include_lead: e.target.checked })} />Cộng lead time vào ngày phủ</label>
        </fieldset>
        <div className="mt-3 space-y-2">
          <Notice tone={five.complete ? 'success' : 'warning'}>{five.complete ? <>Đủ 5 ngày dữ liệu đầy đủ ({fmtDate(five.days[0])} – {fmtDate(five.days[4])}). </> : <>Chưa đủ 5 ngày dữ liệu đầy đủ{five.missing.length > 0 && <> (thiếu {five.missing.map((d) => fmtDate(d)).join(', ')})</>}: nếu chọn 5 ngày, hệ thống vẫn tính theo 2 ngày và báo cần kiểm tra. </>}<b>"Ngày tồn mục tiêu 5" không có nghĩa là lấy trung bình bán 5 ngày.</b> <Link className="underline" to="/production/analysis">Nhập file bán hàng</Link></Notice>
          <div className="flex flex-wrap items-center gap-2">
            {editable && <><Button loading={save.isPending} onClick={() => save.mutate()}>Lưu bản công thức mới</Button><Button variant="ghost" onClick={() => setP({ ...p, ...table.defaults })}>Khôi phục mặc định</Button></>}
            {!editable && <Badge>Chỉ xem: cần quyền Kế hoạch</Badge>}
          </div>
          <ErrorBox error={save.error} />
        </div>
      </Card>
    </div>
  )
}
