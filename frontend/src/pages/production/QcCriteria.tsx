// "Tiêu chí QC": the company's defect catalogue and severity names. No industry thresholds are assumed.
import { useMutation, useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useCapabilities, useRefresh } from '../../components/production-quality-parts'
import type { Criteria } from '../../components/production-quality-model'
import { Button, Card, ErrorBox, Field, Notice, PageHeader, Spinner } from '../../components/ui'
import { get, put } from '../../lib/api'

export default function ProductionQcCriteria() {
  const q = useQuery({ queryKey: ['production', 'qc-criteria'], queryFn: () => get<Criteria>('/production/qc-criteria') })
  return (
    <>
      <PageHeader title="Tiêu chí QC" subtitle="Danh mục mã lỗi và tên mức độ do doanh nghiệp đặt. Thông số, dung sai và checklist nằm trong từng mẫu chốt." />
      <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      {q.isLoading && <Spinner />}
      {q.data && <Editor key={q.data.version} data={q.data} />}
    </>
  )
}

function Editor({ data }: { data: Criteria }) {
  const can = useCapabilities()
  const refresh = useRefresh()
  const editable = can('settings') || can('qc_approve')
  const [codes, setCodes] = useState(data.defect_codes)
  const [severities, setSeverities] = useState(data.severities.join('\n'))
  const save = useMutation({ meta: { success: 'Đã lưu tiêu chí QC.' }, mutationFn: () => put('/production/qc-criteria', { version: data.version, severities: severities.split('\n').map((x) => x.trim()).filter(Boolean), defect_codes: codes }), onSuccess: refresh })
  const edit = (i: number, p: Partial<Criteria['defect_codes'][number]>) => setCodes(codes.map((c, n) => (n === i ? { ...c, ...p } : c)))
  return (
    <div className="space-y-6">
      <Card title="Danh mục lỗi">
        <fieldset disabled={!editable} className="space-y-2">
          {codes.map((c, i) => (
            <div key={i} className="grid grid-cols-1 gap-2 sm:grid-cols-[10rem_minmax(0,1fr)_8rem] sm:items-end">
              <Field label="Mã"><input value={c.code} disabled={i < data.defect_codes.length} onChange={(e) => edit(i, { code: e.target.value.toUpperCase() })} /></Field>
              <Field label="Tên lỗi"><input value={c.name} onChange={(e) => edit(i, { name: e.target.value })} /></Field>
              <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={c.active} onChange={(e) => edit(i, { active: e.target.checked })} />Đang dùng</label>
            </div>
          ))}
          {editable && <Button type="button" size="sm" variant="secondary" onClick={() => setCodes([...codes, { code: '', name: '', active: true }])}><Plus className="h-3.5 w-3.5" />Thêm mã lỗi</Button>}
          <Field label="Mức độ (mỗi dòng một mức)"><textarea rows={4} value={severities} onChange={(e) => setSeverities(e.target.value)} /></Field>
        </fieldset>
        {editable && <Button className="mt-3" loading={save.isPending} onClick={() => save.mutate()}>Lưu tiêu chí</Button>}
        <ErrorBox error={save.error} />
      </Card>
      <Notice tone="info">MVP ghi số lượng thực kiểm; chưa có lấy mẫu AQL và không tự suy kết quả cả lô. Mã lỗi đã dùng không đổi được, chỉ ngừng dùng.</Notice>
    </div>
  )
}
