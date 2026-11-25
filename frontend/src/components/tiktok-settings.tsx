import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Card, ErrorBox, Field, Notice, Spinner } from './ui'
import { get, put } from '../lib/api'
import { ADS_SOURCE_LABEL, type TiktokSettings } from './tiktok-types'

type Form = Record<keyof TiktokSettings, string>
const NUM_KEYS = ['returnRate', 'opsRate', 'adsVat', 'adsTotal'] as const

function toForm(s: TiktokSettings): Form {
  return Object.fromEntries(Object.entries(s).map(([k, v]) => [k, String(v ?? '')])) as Form
}

function Editor({ initial }: { initial: TiktokSettings }) {
  const qc = useQueryClient()
  const [f, setF] = useState<Form>(() => toForm(initial))
  const [saved, setSaved] = useState(false)
  const set = (k: keyof Form, v: string) => { setF((p) => ({ ...p, [k]: v })); setSaved(false) }
  const bad = NUM_KEYS.filter((k) => f[k] === '' || Number.isNaN(Number(f[k])) || Number(f[k]) < 0)
  const m = useMutation({
    mutationFn: () => put<TiktokSettings>('/settings/tiktok', {
      ...Object.fromEntries(NUM_KEYS.map((k) => [k, Number(f[k])])),
      allocation: f.allocation, taxPolicyScope: f.taxPolicyScope, feeVatMode: f.feeVatMode, taxTreatment: f.taxTreatment, adsSource: f.adsSource,
    }),
    onSuccess: (d) => {
      setF(toForm(d)); setSaved(true)
      for (const k of ['tiktok', 'overview', 'settings', 'alerts']) void qc.invalidateQueries({ queryKey: [k] })
    },
  })
  const manualAds = f.adsSource === 'manual'
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (!bad.length) m.mutate() }}>
      <Notice tone="info">Các giả định dưới đây áp dụng cho toàn bộ báo cáo TikTok. Lưu xong, P&amp;L và Tổng quan được tính lại ngay; không cần nhập lại file.</Notice>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Tỷ lệ hoàn dự kiến (%)" hint="Trừ vào GMV, quyết toán và giá vốn để ra số “sau hoàn”.">
          <input type="number" min={0} step="any" inputMode="decimal" value={f.returnRate} onChange={(e) => set('returnRate', e.target.value)} />
        </Field>
        <Field label="Chi phí vận hành (% GMV sau hoàn)">
          <input type="number" min={0} step="any" inputMode="decimal" value={f.opsRate} onChange={(e) => set('opsRate', e.target.value)} />
        </Field>
        <Field label="Thuế ADS (%)" hint="VAT cộng thêm vào ADS để ra ADS thực tế.">
          <input type="number" min={0} step="any" inputMode="decimal" value={f.adsVat} onChange={(e) => set('adsVat', e.target.value)} />
        </Field>
        <Field label="Nguồn ADS">
          <select value={f.adsSource} onChange={(e) => set('adsSource', e.target.value)}>
            {Object.entries(ADS_SOURCE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
        <Field label="Tổng ADS nhập tay (₫)" hint={manualAds ? 'Đang dùng: tổng ADS cả kỳ.' : 'Chỉ dùng khi nguồn ADS là “Nhập tay”.'}>
          <input type="number" min={0} step="any" inputMode="decimal" value={f.adsTotal} disabled={!manualAds} onChange={(e) => set('adsTotal', e.target.value)} />
        </Field>
        <Field label="Cách chia ADS theo ngày">
          <select value={f.allocation} onChange={(e) => set('allocation', e.target.value)}>
            <option value="gmv">Theo tỷ trọng GMV</option><option value="equal">Chia đều theo ngày</option>
          </select>
        </Field>
        <Field label="Phạm vi chính sách thuế TNDN" hint="Tăng thêm 0,5% cơ sở phí từ 29/09/2026.">
          <select value={f.taxPolicyScope} onChange={(e) => set('taxPolicyScope', e.target.value)}>
            <option value="auto">Tự động theo ngày hiệu lực</option><option value="all">Áp dụng cho cả kỳ</option><option value="off">Tắt</option>
          </select>
        </Field>
        <Field label="Phí đã gồm VAT?">
          <select value={f.feeVatMode} onChange={(e) => set('feeVatMode', e.target.value)}>
            <option value="included">Phí đã gồm VAT</option><option value="excluded">Phí chưa gồm VAT</option>
          </select>
        </Field>
        <Field label="Cách tính thuế TNDN tăng thêm" hint="Nếu không trừ, thuế tăng thêm vẫn được thể hiện ở dòng “LN dự phòng thuế”.">
          <select value={f.taxTreatment} onChange={(e) => set('taxTreatment', e.target.value)}>
            <option value="settlement">Không trừ vào lợi nhuận (chỉ hiển thị dự phòng)</option><option value="reserve">Trừ vào lợi nhuận</option>
          </select>
        </Field>
      </div>
      {bad.length > 0 && <Notice tone="danger">Các ô số phải là số không âm.</Notice>}
      <ErrorBox error={m.error} />
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" loading={m.isPending} disabled={bad.length > 0}>Lưu giả định</Button>
        {saved && <span className="text-sm text-emerald-700" role="status">Đã lưu, báo cáo đang tính lại.</span>}
      </div>
    </form>
  )
}

export default function TiktokSettingsCard() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => get<{ tiktok: TiktokSettings }>('/settings') })
  return (
    <Card title="Giả định tính toán TikTok">
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data?.tiktok && <Editor initial={q.data.tiktok} />}
    </Card>
  )
}
