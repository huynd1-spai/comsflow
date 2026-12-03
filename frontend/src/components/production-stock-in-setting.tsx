import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Button, Card, ErrorBox, Field, Notice, Spinner } from './ui'
import { useLookups } from './production-parts'
import { get, put } from '../lib/api'

export interface StockInSetting { enabled: boolean; warehouse_id: number | null; warehouse_name: string; version: number }
export interface ProductionSettings { stock_in: StockInSetting; can_edit: boolean }

export const useProductionSettings = () => useQuery({ queryKey: ['production', 'settings'], queryFn: () => get<ProductionSettings>('/production/settings') })

/**
 * "Nhập kho khi duyệt QC": off by default. When on, approving a QC batch posts the ACCEPTED units (never rework or reject) into
 * the shared stock ledger of the chosen warehouse. Receiving goods alone never moves stock.
 */
export function StockInSettingCard() {
  const qc = useQueryClient()
  const settings = useProductionSettings()
  const lk = useLookups()
  const current = settings.data?.stock_in
  const [enabled, setEnabled] = useState(false)
  const [wh, setWh] = useState('')
  useEffect(() => { if (current) { setEnabled(current.enabled); setWh(current.warehouse_id ? String(current.warehouse_id) : '') } }, [current])
  const save = useMutation({
    meta: { success: 'Đã lưu thiết lập nhập kho.' },
    mutationFn: () => put<StockInSetting>('/production/settings/stock-in', { enabled, warehouse_id: wh ? Number(wh) : null, version: current?.version ?? 0 }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['production'] }) },
  })
  const canEdit = !!settings.data?.can_edit
  const dirty = !!current && (enabled !== current.enabled || (wh ? Number(wh) : null) !== current.warehouse_id)
  const warehouses = lk.data?.warehouses ?? []
  return (
    <Card title="Nhập kho khi duyệt QC" description="Hàng đạt QC có tự cộng vào sổ kho hay không. Nhận hàng về xưởng chưa bao giờ tăng tồn.">
      {settings.isLoading ? <Spinner /> : (
        <div className="space-y-3">
          <ErrorBox error={settings.error} />
          <Notice tone={current?.enabled ? 'success' : 'info'}>
            {current?.enabled
              ? <>Đang bật: mỗi lần duyệt lô QC, số lượng <b>đạt</b> được nhập vào kho <b>{current.warehouse_name || '—'}</b> (hàng sửa lại hoặc loại không vào kho). Dòng nhập kho đã ghi <b>không tự hủy</b> được; nếu cần sửa số tồn, dùng “Điều chỉnh tồn”.</>
              : <>Đang tắt: duyệt QC chỉ ghi nhận số đạt cho lệnh sản xuất, không thay đổi tồn kho. Bật và chọn kho để từ lần duyệt sau hàng đạt được nhập kho.</>}
          </Notice>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!canEdit} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />Tự nhập kho phần hàng đạt khi duyệt QC</label>
          <div className="max-w-sm">
            <Field label="Kho nhận hàng" hint="Chỉ các kho đang hoạt động trong Master Data.">
              <select disabled={!canEdit} value={wh} onChange={(e) => setWh(e.target.value)}>
                <option value="">Chưa chọn kho</option>
                {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            </Field>
          </div>
          <ErrorBox error={save.error} />
          {canEdit ? <Button type="button" disabled={!dirty || (enabled && !wh)} loading={save.isPending} onClick={() => save.mutate()}>Lưu thiết lập</Button>
            : <p className="text-sm text-ink-500">Chỉ người có quyền thiết lập mới đổi được mục này.</p>}
          {enabled && !wh && <p className="text-sm text-danger">Chọn kho nhận hàng trước khi bật.</p>}
        </div>
      )}
    </Card>
  )
}
