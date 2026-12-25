import { useQuery } from '@tanstack/react-query'
import { DatabaseBackup, Download, Lock } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, ErrorBox, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { ImportWizard } from '../../components/bi-import'
import { downloadFile, type ExportCatalog } from '../../components/bi-model'
import { useAuth } from '../../context/AuthContext'
import { get } from '../../lib/api'

export default function BiDataTools() {
  const { workspace } = useAuth()
  const canImport = !!workspace?.can.master_write
  const q = useQuery({ queryKey: ['bi', 'export-catalog'], queryFn: () => get<ExportCatalog>('/bi/export') })
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [includeAudit, setIncludeAudit] = useState(false)

  const run = async (key: string, path: string, query: Record<string, string | boolean>, name: string) => {
    setBusy(key); setError(null)
    try { await downloadFile(path, query, name) } catch (e) { setError(e) } finally { setBusy(null) }
  }
  const c = q.data

  return (
    <>
      <PageHeader title="Import / Export" subtitle="Xuất dữ liệu của workspace, sao lưu toàn bộ và nhập dữ liệu gốc từ file." />
      <div className="space-y-6">
        <ErrorBox error={q.error ?? error} onRetry={() => q.refetch()} />

        <Card title="Xuất dữ liệu (CSV hoặc JSON)">
          <p className="mb-3 text-sm text-ink-500">CSV mở bằng Excel hiển thị đúng tiếng Việt. File chỉ chứa dữ liệu của workspace hiện tại, không có mật khẩu hay khóa API. Mỗi lần xuất được ghi vào Audit log.</p>
          {q.isLoading ? <Spinner /> : c && (
            <Table head={[{ label: 'Dữ liệu' }, { label: 'Quyền' }, { label: '' }]}>
              {c.entities.map((e) => (
                <tr key={e.entity}>
                  <Td>
                    <div className="font-medium">{e.label}</div><code className="text-xs text-ink-500">{e.entity}</code>
                    <details className="mt-1 text-xs text-ink-500"><summary className="cursor-pointer">Các cột ({e.columns.length})</summary><p className="mt-1 max-w-md">{e.columns.join(', ')}</p></details>
                  </Td>
                  <Td>{e.access === 'finance' ? <Badge tone="amber">Owner/Admin</Badge> : <Badge tone="gray">Mọi vai trò có quyền BI</Badge>}</Td>
                  <Td className="whitespace-nowrap text-right">
                    {e.allowed ? (
                      <>
                        <Button size="sm" variant="secondary" loading={busy === `${e.entity}-csv`} onClick={() => run(`${e.entity}-csv`, `/bi/export/${e.entity}`, { format: 'csv' }, `${e.entity}.csv`)}><Download className="h-3.5 w-3.5" />CSV</Button>{' '}
                        <Button size="sm" variant="secondary" loading={busy === `${e.entity}-json`} onClick={() => run(`${e.entity}-json`, `/bi/export/${e.entity}`, { format: 'json' }, `${e.entity}.json`)}><Download className="h-3.5 w-3.5" />JSON</Button>
                      </>
                    ) : <span className="inline-flex items-center gap-1 text-xs text-ink-500"><Lock className="h-3.5 w-3.5" />Chỉ Owner/Admin (có giá vốn / tài chính)</span>}
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>

        <Card title="Sao lưu toàn bộ (JSON)">
          <div className="space-y-3 text-sm">
            <p>Một file JSON có phiên bản (<code>backupVersion {c?.backup_version ?? 1}</code>, <code>exportedAt</code>, <code>workspace</code>) chứa mọi bảng dữ liệu của workspace: Master Data, đơn hàng, chi phí, sổ thu chi, báo cáo đã lưu, dữ liệu đã nhập từ sàn, tồn kho, cấu hình các phân hệ.</p>
            <Notice tone="warning"><strong>Chưa hỗ trợ khôi phục từ file sao lưu.</strong> File này dùng để lưu trữ, đối chiếu hoặc chuyển dữ liệu thủ công; hệ thống chưa có chức năng nạp lại. Không chứa mật khẩu, mã băm khóa API hay dữ liệu workspace khác.</Notice>
            {c?.backup_allowed ? (
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2"><input type="checkbox" checked={includeAudit} onChange={(e) => setIncludeAudit(e.target.checked)} />Kèm Audit log (có thể rất lớn)</label>
                <Button loading={busy === 'backup'} onClick={() => run('backup', '/bi/export/backup', { include_audit: includeAudit }, 'comsflow-backup.json')}><DatabaseBackup className="h-4 w-4" />Tải bản sao lưu</Button>
              </div>
            ) : <Notice tone="info">Chỉ Owner/Admin được tải bản sao lưu toàn bộ.</Notice>}
          </div>
        </Card>

        <Card title="Nhập dữ liệu gốc từ file">
          {canImport ? <ImportWizard /> : <Notice tone="info">Bạn chỉ có quyền xem. Owner, Admin và Quản lý mới được nhập dữ liệu.</Notice>}
        </Card>
      </div>
    </>
  )
}
