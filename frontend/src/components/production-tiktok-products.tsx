// Products of the linked TikTok Shop: what code the system reads from each, and (on request) its colours and sizes.
import { useMutation } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { get, put } from '../lib/api'
import { fmtNum } from '../lib/format'
import { Badge, Button, Empty, ErrorBox, Notice, Table, Td } from './ui'
import { NoTikTokShop } from './tiktok-shops'

interface Product {
  id: string; title: string; status: string; skus: number; seller_skus: number; stock: number | null
  price_min: number; price_max: number; code: string; in_catalogue: boolean; chosen: string; read_code: string
}
interface Variant { color: string; size: string; seller_sku: string; price: number; stock: number | null; in_catalogue: boolean }
interface Listed { shops: { id: string; name: string; error: string; total?: number; products?: Product[] }[]; codes: { code: string; name: string }[]; quota_left: string | null }
interface Detail { variants: Variant[]; quota_left: string | null }

const STATUS: Record<string, string> = {
  ACTIVATE: 'Đang bán', DRAFT: 'Nháp', PENDING: 'Chờ duyệt', FAILED: 'Không qua duyệt', SELLER_DEACTIVATED: 'Shop đã tắt',
  PLATFORM_DEACTIVATED: 'Sàn đã tắt', FREEZE: 'Bị đóng băng', DELETED: 'Đã xóa',
}
const price = (p: Product) => !p.price_min ? '—' : p.price_min === p.price_max ? fmtNum(p.price_min) : `${fmtNum(p.price_min)} – ${fmtNum(p.price_max)}`

function CodeChoice({ product, chosen, codes, busy, onChoose }:
  { product: Product; chosen: string; codes: { code: string; name: string }[]; busy: boolean; onChoose: (code: string) => void }) {
  const code = chosen || product.read_code
  const known = codes.some((c) => c.code === code)
  return (
    <div className="space-y-1">
      <select className="!w-44" aria-label={`Mã nội bộ của ${product.title}`} value={chosen} disabled={busy} onChange={(e) => onChoose(e.target.value)}>
        <option value="">{product.read_code ? `Tự đọc: ${product.read_code}` : 'Chọn mã…'}</option>
        {chosen && !codes.some((c) => c.code === chosen) && <option value={chosen}>{chosen}</option>}
        {codes.map((c) => <option key={c.code} value={c.code}>{c.code}{c.name && ` · ${c.name}`}</option>)}
      </select>
      <div>{code ? <Badge tone={known ? 'green' : 'amber'}>{known ? (chosen ? 'Đã ghép' : 'Có trong danh mục') : 'Chưa có trong danh mục'}</Badge> : <Badge tone="amber">Chưa có mã</Badge>}</div>
    </div>
  )
}

export function TikTokProducts({ onCodeChange }: { onCodeChange?: () => void }) {
  const [open, setOpen] = useState('')
  const [details, setDetails] = useState<Record<string, Detail>>({}) // kept: each look costs quota
  const [saved, setSaved] = useState<Record<string, string>>({}) // choices made since the list was read
  const list = useMutation({ mutationFn: () => get<Listed>('/production/sales/tiktok/products'), onSuccess: () => setSaved({}) })
  const choose = useMutation({
    mutationFn: (v: { product: string; code: string }) => put<{ code: string }>(`/production/sales/tiktok/products/${v.product}/code`, { code: v.code }),
    onSuccess: (_r, v) => {
      setSaved((c) => ({ ...c, [v.product]: v.code }))
      setDetails(({ [v.product]: _old, ...rest }) => rest) // colours and sizes are matched against the code
      if (open === v.product) setOpen('')
      onCodeChange?.()
    },
  })
  const detail = useMutation({
    mutationFn: (v: { shop: string; product: string }) => get<Detail>(`/production/sales/tiktok/products/${v.product}`, { shop_id: v.shop }),
    onSuccess: (r, v) => setDetails((d) => ({ ...d, [v.product]: r })),
  })
  const toggle = (shop: string, product: string) => {
    const next = open === product ? '' : product
    setOpen(next)
    detail.reset()
    if (next && !details[next]) detail.mutate({ shop, product })
  }
  const data = list.data
  const quota = detail.data?.quota_left ?? data?.quota_left
  return (
    <div className="space-y-3">
      <Button loading={list.isPending} onClick={() => list.mutate()}>Lấy sản phẩm</Button>
      <ErrorBox error={list.error ?? choose.error} />
      {data && data.codes.length === 0 && <Notice tone="warning">Danh mục sản xuất chưa có mã nào. Tạo mã ở mục Sản phẩm rồi mới ghép được.</Notice>}
      {data && data.shops.length === 0 && <NoTikTokShop />}
      {data?.shops.map((s) => (
        s.error || !s.products ? <Notice key={s.id} tone="warning"><b>{s.name}</b>: không lấy được sản phẩm. {s.error}</Notice> : (
        <section key={s.id} className="space-y-2">
          <h3 className="font-semibold">{s.name} · {fmtNum(s.total ?? 0)} sản phẩm</h3>
          {(s.total ?? 0) > s.products.length && <Notice tone="warning">Chỉ hiển thị {fmtNum(s.products.length)} sản phẩm đầu.</Notice>}
          {s.products.length === 0 ? <Empty>Shop chưa có sản phẩm.</Empty> : (
            <Table head={[{ label: 'Sản phẩm' }, { label: 'Giá · tồn TikTok', right: true }, { label: 'Mã nội bộ' }]}>
              {s.products.map((p) => (
                <Fragment key={p.id}>
                  <tr>
                    <Td className="min-w-56 whitespace-normal">{p.title}<div className="text-xs text-ink-500">{STATUS[p.status] ?? p.status} · {p.skus} SKU · {p.seller_skus ? `${p.seller_skus} có Seller SKU` : 'chưa có Seller SKU'}</div>
                      <Button size="sm" variant="ghost" aria-expanded={open === p.id} onClick={() => toggle(s.id, p.id)}>{open === p.id ? 'Thu gọn' : 'Xem màu · size'}</Button></Td>
                    <Td right>{price(p)}<div className="text-xs text-ink-500">tồn {fmtNum(p.stock)}</div></Td>
                    <Td><CodeChoice product={p} chosen={saved[p.id] ?? p.chosen} codes={data.codes} busy={choose.isPending} onChoose={(code) => choose.mutate({ product: p.id, code })} /></Td>
                  </tr>
                  {open === p.id && (
                    <tr className="bg-ink-50"><td colSpan={3} className="px-4 py-3">
                      {detail.isPending && <span className="text-ink-500">Đang lấy…</span>}
                      <ErrorBox error={detail.error} />
                      {details[p.id] && (
                        <ul className="grid gap-x-4 gap-y-1 sm:grid-cols-2">
                          {details[p.id].variants.map((v, i) => (
                            <li key={i} className="flex flex-wrap items-center gap-x-2">
                              <b>{v.color || 'Không rõ màu'} · {v.size || '?'}</b><span className="text-ink-500">tồn {fmtNum(v.stock)}</span>
                              {v.in_catalogue && <Badge tone="green">Khớp danh mục</Badge>}
                            </li>
                          ))}
                        </ul>
                      )}
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </Table>
          )}
        </section>
        )
      ))}
      {quota != null && <p className="text-xs text-ink-500">Hạn mức TikToday còn lại: {quota} lượt. Mỗi lần mở màu · size tốn 1 lượt.</p>}
    </div>
  )
}
