import { useMutation, useQuery } from '@tanstack/react-query'
import { Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AccountFormModal } from '../../components/marketing-forms'
import { fmtRoi, type Account, type KocRow } from '../../components/marketing-model'
import { ConfirmModal, DataNote, Flash, ReadOnlyNote, useFlash, useInvalidateMk, useMkWrite } from '../../components/marketing-ui'
import type { PartnerDto } from '../../components/master-model'
import { PartnerFormModal } from '../../components/master-partner-form'
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, Spinner, Table, Td } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { del, get } from '../../lib/api'
import { fmtDate, fmtNum } from '../../lib/format'

export default function Kocs() {
  const canWrite = useMkWrite()
  const canMaster = !!useAuth().workspace?.can.master_write
  const invalidate = useInvalidateMk()
  const flash = useFlash()
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  useEffect(() => { const t = window.setTimeout(() => setQ(search.trim()), 300); return () => window.clearTimeout(t) }, [search])
  const list = useQuery({ queryKey: ['marketing', 'kocs', q, status], queryFn: () => get<{ items: KocRow[]; note: string }>('/marketing/kocs', { q: q || undefined, status: status || undefined }) })
  const rows = list.data?.items ?? []

  const [partnerForm, setPartnerForm] = useState<{ p: PartnerDto | null } | null>(null)
  const [accForm, setAccForm] = useState<{ koc: KocRow; account: Account | null } | null>(null)
  const [delAcc, setDelAcc] = useState<Account | null>(null)
  const remove = useMutation({ mutationFn: (a: Account) => del(`/marketing/accounts/${a.id}`), onSuccess: () => { setDelAcc(null); flash.ok('Đã xóa tài khoản TikTok.'); invalidate() } })

  function editPartner(k: KocRow) {
    // the KOC itself is a Master Data partner: load it fresh so we never overwrite fields that this page does not show
    void get<PartnerDto[]>('/master/partners', { type: 'koc', q: k.code }).then((ps) => {
      const p = ps.find((x) => x.id === k.id)
      if (p) setPartnerForm({ p })
    })
  }

  return (
    <>
      <PageHeader title="Danh sách KOC & tài khoản TikTok" subtitle="KOC là đối tác loại KOC trong Dữ liệu gốc; trang này bổ sung tài khoản TikTok và theo dõi hiệu quả."
        actions={canMaster ? <Button onClick={() => setPartnerForm({ p: null })}><Plus className="h-4 w-4" />Thêm KOC</Button> : undefined} />
      <div className="space-y-4">
        {!canWrite && <ReadOnlyNote />}
        <Notice tone="info">Thông tin liên hệ của KOC (mã, tên, SĐT, hoa hồng mặc định) nằm ở <Link to="/master/partners" className="font-medium underline">Dữ liệu gốc &gt; Đối tác</Link>. Số người theo dõi do bạn nhập tay (chưa có kết nối API TikTok).</Notice>
        <Flash items={flash.items} />
        <Card padded={false}>
          <div className="flex flex-wrap items-end gap-3 p-4">
            <label className="field block min-w-[14rem] flex-1"><span>Tìm theo mã, tên, SĐT hoặc handle</span>
              <div className="relative"><Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-300" aria-hidden /><input type="search" className="!pl-8" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="VD: linh hoặc @linh.beauty" /></div>
            </label>
            <label className="field block w-44"><span>Trạng thái KOC</span><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Tất cả</option><option value="active">Đang dùng</option><option value="inactive">Ngừng dùng</option></select></label>
          </div>
          {list.isLoading && <Spinner />}
          <div className="px-4 pb-3"><ErrorBox error={list.error} onRetry={() => list.refetch()} /></div>
          {!list.isLoading && rows.length === 0 && <div className="p-4"><Empty>{q ? 'Không có KOC khớp từ khóa.' : 'Chưa có KOC. Thêm KOC (đối tác loại KOC) rồi gắn tài khoản TikTok.'}</Empty></div>}
          {rows.length > 0 && (
            <Table head={[{ label: 'KOC' }, { label: 'Tài khoản TikTok' }, { label: 'Người theo dõi', right: true }, { label: 'Booking', right: true }, { label: 'GMV (nhập)', right: true }, { label: 'ROI', right: true }, { label: 'Phải trả', right: true }, { label: 'Còn nợ', right: true }, { label: 'Thao tác', right: true }]}>
              {rows.map((k) => (
                <tr key={k.id} className="align-top">
                  <Td><div className="font-medium">{k.name}</div><div className="text-xs text-ink-500">{k.code}{k.phone ? ` · ${k.phone}` : ''}</div>{k.status === 'inactive' && <Badge tone="gray">Ngừng dùng</Badge>}</Td>
                  <Td>
                    {k.accounts.length === 0 ? <span className="text-xs text-ink-500">Chưa có tài khoản</span> : (
                      <ul className="space-y-1">
                        {k.accounts.map((a) => (
                          <li key={a.id} className="flex flex-wrap items-center gap-1.5 text-sm">
                            <span className="font-medium">@{a.handle}</span>{a.status === 'inactive' && <Badge tone="gray">Ngừng dùng</Badge>}
                            <span className="text-xs text-ink-500">{fmtNum(a.followers)} theo dõi{a.category ? ` · ${a.category}` : ''}{a.last_synced_at ? ` · dữ liệu cập nhật ${fmtDate(a.last_synced_at)}` : ''}</span>
                            {canWrite && <>
                              <button className="rounded p-1 text-ink-500 hover:bg-ink-100" aria-label={`Sửa @${a.handle}`} onClick={() => setAccForm({ koc: k, account: a })}><Pencil className="h-3.5 w-3.5" /></button>
                              <button className="rounded p-1 text-rose-600 hover:bg-rose-50" aria-label={`Xóa @${a.handle}`} onClick={() => { remove.reset(); setDelAcc(a) }}><Trash2 className="h-3.5 w-3.5" /></button>
                            </>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </Td>
                  <Td right>{fmtNum(k.followers)}</Td><Td right>{k.stats.bookings}</Td><Td right>{fmtNum(k.stats.gmv)}</Td><Td right>{fmtRoi(k.stats.roi)}</Td>
                  <Td right>{fmtNum(k.stats.total_due)}</Td><Td right className={k.stats.outstanding < 0 ? 'text-rose-600' : k.stats.outstanding > 0 ? 'text-amber-700' : ''}>{fmtNum(k.stats.outstanding)}</Td>
                  <Td right>
                    <div className="flex flex-wrap justify-end gap-1">
                      {canWrite && <Button size="sm" variant="secondary" onClick={() => setAccForm({ koc: k, account: null })}><Plus className="h-3.5 w-3.5" />Tài khoản</Button>}
                      {canMaster && <Button size="sm" variant="ghost" aria-label={`Sửa KOC ${k.name}`} onClick={() => editPartner(k)}><Pencil className="h-3.5 w-3.5" /></Button>}
                    </div>
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <DataNote>GMV và ROI trên trang này là từ dữ liệu nhập / nhập tay (nội dung đã đăng hoặc đã xác minh), tính trên toàn bộ thời gian; ROI = GMV / số đã chi (chưa chi thì hiển thị —).</DataNote>
      </div>

      {partnerForm && <PartnerFormModal partner={partnerForm.p} defaultType="koc" onClose={() => setPartnerForm(null)} onSaved={(p) => { setPartnerForm(null); flash.ok(`Đã lưu KOC ${p.name}. Hãy thêm tài khoản TikTok cho KOC này.`); invalidate() }} />}
      {accForm && <AccountFormModal account={accForm.account} partner={accForm.koc} onClose={() => setAccForm(null)} onSaved={() => { setAccForm(null); flash.ok('Đã lưu tài khoản TikTok.'); invalidate() }} />}
      {delAcc && <ConfirmModal title="Xóa tài khoản TikTok" confirmLabel="Xóa tài khoản" variant="danger" loading={remove.isPending} error={remove.error} onClose={() => setDelAcc(null)} onConfirm={() => remove.mutate(delAcc)}>
        Xóa tài khoản <strong>@{delAcc.handle}</strong> khỏi KOC. KOC, booking và nội dung đã có không bị xóa. Nếu tài khoản đã gắn booking, hệ thống sẽ từ chối: hãy sửa tài khoản và đặt Ngừng dùng.
      </ConfirmModal>}
    </>
  )
}
