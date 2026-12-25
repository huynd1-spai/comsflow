// The TikTok Shops this workspace reads through TikToday: add by authorisation link, switch on or off, remove.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Plus, RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { get, patch, post } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Badge, Button, Card, ConfirmDialog, CopyButton, Empty, ErrorBox, Notice, Spinner, Table, Td, toastResult } from './ui'

interface Shop { shop_id: string; name: string; region: string; enabled: boolean; linked: boolean; counts_sales: boolean }
interface Listing { ready: boolean; shops: Shop[]; removed: Shop[]; link_expires_at: string | null }
interface NewLink { url: string; expires_at: string; quota_left: string | null }
interface Refreshed { added: string[]; quota_left: string | null }

const when = (iso: string) => new Date(iso).toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' })

/** Shown where a TikTok screen has nothing to read. */
export function NoTikTokShop() {
  return <Empty>Chưa có shop TikTok nào đang bật. Owner/Admin thêm ở <Link className="font-semibold text-brand-700 underline" to="/master/shops">Kênh bán / Shop / Sàn</Link>.</Empty>
}

function Switch({ on, label, disabled, onToggle }: { on: boolean; label: string; disabled: boolean; onToggle: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={onToggle}
      className="inline-flex min-h-10 items-center gap-2 disabled:opacity-50">
      <span className={clsx('relative h-6 w-11 shrink-0 rounded-full transition', on ? 'bg-brand-600' : 'bg-ink-300')}>
        <span className={clsx('absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all', on ? 'left-[22px]' : 'left-0.5')} />
      </span>
      <span className="w-8 text-left">{on ? 'Bật' : 'Tắt'}</span>
    </button>
  )
}

export function TikTokShopsCard() {
  const qc = useQueryClient()
  const [remove, setRemove] = useState<Shop | null>(null)
  const [quota, setQuota] = useState<string | null>(null)
  const list = useQuery({ queryKey: ['tiktok-shops'], queryFn: () => get<Listing>('/tiktok-shop/shops') })
  const reload = () => qc.invalidateQueries({ queryKey: ['tiktok-shops'] })
  const link = useMutation({
    mutationFn: () => post<NewLink>('/tiktok-shop/shops/link'),
    onSuccess: (r) => { setQuota(r.quota_left); void reload() },
  })
  const check = useMutation({
    mutationFn: () => post<Refreshed>('/tiktok-shop/shops/refresh'),
    onSuccess: (r) => {
      setQuota(r.quota_left)
      toastResult(r.added.length ? `Đã thêm: ${r.added.join(', ')}.` : 'Đã kiểm tra, không có shop mới.')
      if (r.added.length) link.reset()
      void reload()
    },
  })
  const change = useMutation({
    mutationFn: ({ id, ...body }: { id: string; enabled?: boolean; removed?: boolean; counts_sales?: boolean }) => patch<Shop>(`/tiktok-shop/shops/${id}`, body),
    onSuccess: () => { setRemove(null); void reload(); void qc.invalidateQueries({ queryKey: ['production', 'tiktok-sync'] }) },
  })
  const data = list.data
  const on = data?.shops.filter((s) => s.enabled).length ?? 0

  return (
    <Card
      title={`TikTok Shop liên kết${data ? ` (${fmtNum(on)}/${fmtNum(data.shops.length)} đang bật)` : ''}`}
      description="“Lấy dữ liệu”: xem đơn, sản phẩm, quyết toán. “Tính số bán”: đơn của shop được đồng bộ vào số bán và gối hàng, chỉ bật cho shop bán thật."
      actions={data?.ready ? (
        <>
          <Button variant="secondary" loading={check.isPending} onClick={() => check.mutate()}><RefreshCw className="h-4 w-4" aria-hidden />Kiểm tra shop mới</Button>
          <Button loading={link.isPending} onClick={() => link.mutate()}><Plus className="h-4 w-4" aria-hidden />Thêm shop TikTok</Button>
        </>
      ) : undefined}
    >
      <div className="space-y-3 text-sm">
        {list.isLoading && <Spinner />}
        <ErrorBox error={list.error} onRetry={() => list.refetch()} />
        <ErrorBox error={link.error ?? check.error ?? (remove ? null : change.error)} />
        {data && !data.ready && <Notice tone="info">Máy chủ chưa được cấu hình key TikToday nên chưa liên kết được shop.</Notice>}
        {link.data && (
          <Notice tone="info">
            <p><b>Gửi link này cho chủ shop.</b> Họ đăng nhập TikTok Shop và đồng ý, rồi bạn bấm “Kiểm tra shop mới”. Link dùng một lần, hết hạn lúc {when(link.data.expires_at)}.</p>
            <p className="mt-2 flex items-center gap-1"><a className="min-w-0 truncate font-semibold underline" href={link.data.url} target="_blank" rel="noreferrer">{link.data.url}</a><CopyButton value={link.data.url} label="link" /></p>
          </Notice>
        )}
        {!link.data && data?.link_expires_at && <p className="text-ink-500">Đang có link chờ chủ shop đồng ý (hết hạn {when(data.link_expires_at)}). Họ đồng ý xong thì bấm “Kiểm tra shop mới”.</p>}
        {data && data.shops.length === 0 && <Empty>Chưa có shop nào. Bấm “Thêm shop TikTok” để lấy link.</Empty>}
        {data && data.shops.length > 0 && (
          <Table head={[{ label: 'Shop' }, { label: 'Lấy dữ liệu' }, { label: 'Tính số bán' }, { label: 'Thao tác', right: true }]}>
            {data.shops.map((s) => (
              <tr key={s.shop_id}>
                <Td className="whitespace-normal font-medium">{s.name}{s.region && ` (${s.region})`}
                  <div className="text-xs font-normal text-ink-500">{s.shop_id}</div>
                  {!s.linked && <Badge tone="amber">Mất liên kết, cần thêm lại</Badge>}
                </Td>
                <Td><Switch on={s.enabled} label={`Lấy dữ liệu của ${s.name}`} disabled={change.isPending} onToggle={() => change.mutate({ id: s.shop_id, enabled: !s.enabled })} /></Td>
                <Td><Switch on={s.counts_sales} label={`Tính số bán của ${s.name}`} disabled={change.isPending || !s.enabled} onToggle={() => change.mutate({ id: s.shop_id, counts_sales: !s.counts_sales })} /></Td>
                <Td right><Button size="sm" variant="ghost" onClick={() => { change.reset(); setRemove(s) }}>Xóa</Button></Td>
              </tr>
            ))}
          </Table>
        )}
        {data && data.removed.length > 0 && (
          <details>
            <summary className="cursor-pointer text-ink-500">Shop đã xóa ({fmtNum(data.removed.length)})</summary>
            <ul className="mt-2 space-y-1">
              {data.removed.map((s) => (
                <li key={s.shop_id} className="flex flex-wrap items-center justify-between gap-2">
                  <span>{s.name}</span>
                  <Button size="sm" variant="secondary" disabled={change.isPending} onClick={() => change.mutate({ id: s.shop_id, removed: false })}>Thêm lại</Button>
                </li>
              ))}
            </ul>
          </details>
        )}
        {quota != null && <p className="text-xs text-ink-500">Hạn mức TikToday còn lại: {quota} lượt. Thêm và kiểm tra shop tốn 1 lượt mỗi lần.</p>}
      </div>
      {remove && (
        <ConfirmDialog title="Xóa shop?" loading={change.isPending} error={change.error} onClose={() => setRemove(null)} onConfirm={() => change.mutate({ id: remove.shop_id, removed: true })}>
          App sẽ ngừng lấy dữ liệu của <strong>{remove.name}</strong>. Bạn có thể thêm lại trong “Shop đã xóa”. Muốn ngắt hẳn quyền đọc, chủ shop gỡ uỷ quyền trong Seller Center của TikTok Shop.
        </ConfirmDialog>
      )}
    </Card>
  )
}
