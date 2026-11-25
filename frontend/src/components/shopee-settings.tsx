import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Card, ErrorBox, Field, Notice, Spinner } from './ui'
import { get, put } from '../lib/api'
import type { ShopeeSettings } from './shopee-types'

const NUM = ['returnRate', 'agencyRate', 'returnCostRecovery', 'adsVatRate'] as const

function Editor({ initial }: { initial: ShopeeSettings }) {
  const qc = useQueryClient()
  const mk = (s: ShopeeSettings) => ({ returnRate: String(s.returnRate), agencyRate: String(s.agencyRate), returnCostRecovery: String(s.returnCostRecovery), adsVatRate: String(s.adsVatRate), agencyBase: s.agencyBase })
  const [f, setF] = useState(() => mk(initial))
  const [saved, setSaved] = useState(false)
  const set = (k: keyof typeof f, v: string) => { setF((p) => ({ ...p, [k]: v })); setSaved(false) }
  const bad = NUM.filter((k) => f[k] === '' || Number.isNaN(Number(f[k])) || Number(f[k]) < 0 || (k !== 'adsVatRate' && Number(f[k]) > 100))
  const m = useMutation({
    mutationFn: () => put<ShopeeSettings>('/settings/shopee', { ...Object.fromEntries(NUM.map((k) => [k, Number(f[k])])), agencyBase: f.agencyBase }),
    onSuccess: (d) => {
      setF(mk(d)); setSaved(true)
      for (const k of ['shopee', 'overview', 'settings', 'alerts']) void qc.invalidateQueries({ queryKey: [k] })
    },
  })
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (!bad.length) m.mutate() }}>
      <Notice tone="info">Thay đổi giả định được tính lại ngay trên báo cáo Shopee và Tổng quan; không phải nhập lại file.</Notice>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Tỷ lệ hoàn dự phòng (%)" hint="Trích dự phòng trên doanh thu hợp lệ."><input type="number" min={0} max={100} step="any" inputMode="decimal" value={f.returnRate} onChange={(e) => set('returnRate', e.target.value)} /></Field>
        <Field label="Tỷ lệ phí agency (%)"><input type="number" min={0} max={100} step="any" inputMode="decimal" value={f.agencyRate} onChange={(e) => set('agencyRate', e.target.value)} /></Field>
        <Field label="Cơ sở tính agency">
          <select value={f.agencyBase} onChange={(e) => set('agencyBase', e.target.value)}>
            <option value="net-sales">Doanh thu sau hoàn dự phòng</option><option value="post-fees">Doanh thu sau hoàn và sau phí sàn</option>
          </select>
        </Field>
        <Field label="Thu hồi giá vốn hàng hoàn (%)" hint="100% = hàng hoàn nhập lại kho đủ, giá vốn được hoàn lại."><input type="number" min={0} max={100} step="any" inputMode="decimal" value={f.returnCostRecovery} onChange={(e) => set('returnCostRecovery', e.target.value)} /></Field>
        <Field label="Thuế/VAT ADS (%)" hint="Cộng thêm vào chi phí ADS khi ADS được trừ."><input type="number" min={0} step="any" inputMode="decimal" value={f.adsVatRate} onChange={(e) => set('adsVatRate', e.target.value)} /></Field>
      </div>
      {bad.length > 0 && <Notice tone="danger">Các ô số phải là số không âm (tỷ lệ tối đa 100%).</Notice>}
      <ErrorBox error={m.error} />
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" loading={m.isPending} disabled={bad.length > 0}>Lưu giả định</Button>
        {saved && <span className="text-sm text-emerald-700" role="status">Đã lưu, báo cáo đang tính lại.</span>}
      </div>
    </form>
  )
}

export default function ShopeeSettingsCard() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => get<{ shopee: ShopeeSettings }>('/settings') })
  return (
    <Card title="Giả định tính toán Shopee">
      {q.isLoading && <Spinner />}
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.data?.shopee && <Editor initial={q.data.shopee} />}
    </Card>
  )
}
