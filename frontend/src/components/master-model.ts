// Master Data: API shapes (mirror backend/app/routers/masterdata.py) and shared constants/helpers.

export type MasterStatus = 'active' | 'inactive'
export type CostStatus = 'structure' | 'unit' | 'none'

export interface SkuDto { id: number; sku_code: string; variation: string; list_price: number | null; barcode: string; status: MasterStatus }
export interface ProductDto {
  id: string; code: string; name: string; category: string; unit: string; status: MasterStatus
  cost_parent_code: string; note: string; cost_status: CostStatus; skus: SkuDto[]
}

export type ShopChannel = 'tiktok' | 'shopee' | 'retail' | 'wholesale' | 'internal' | 'other'
export interface ShopDto { id: number; channel: ShopChannel; code: string; name: string; status: MasterStatus; note: string }

export interface LocationDto { id: number; code: string; name: string; note: string }
export interface WarehouseDto { id: number; code: string; name: string; address: string; status: MasterStatus; note: string; locations: LocationDto[] }

export type PartnerType = 'koc' | 'agency' | 'supplier' | 'carrier' | 'customer'
export interface PartnerDto {
  id: string; type: PartnerType; code: string; name: string; phone: string; email: string; tax_code: string
  address: string; status: MasterStatus; note: string; extra: Record<string, string | number>
}

export type Role = 'owner' | 'admin' | 'manager' | 'accountant' | 'viewer'
export interface MemberDto {
  user_id: string; email: string; full_name: string; role: Role; is_active: boolean
  can: { finance: boolean; master_write: boolean; orders_read: boolean; orders_write: boolean }
}
export interface MembersResponse { members: MemberDto[]; roles: Role[]; matrix: Record<string, string> }

export interface UnmappedCode { code: string; orders: number; channels: string[] }
export interface OrdersSummaryLite { unmapped_codes: UnmappedCode[] }

export const CHANNEL_OPTIONS: { value: ShopChannel; label: string }[] = [
  { value: 'tiktok', label: 'TikTok Shop' },
  { value: 'shopee', label: 'Shopee' },
  { value: 'retail', label: 'Bán lẻ' },
  { value: 'wholesale', label: 'Bán sỉ' },
  { value: 'internal', label: 'Nội bộ' },
  { value: 'other', label: 'Khác' },
]
export const CHANNEL_NAME: Record<string, string> = Object.fromEntries(CHANNEL_OPTIONS.map((c) => [c.value, c.label]))

export const PARTNER_TYPES: { value: PartnerType; label: string; short: string }[] = [
  { value: 'koc', label: 'KOC', short: 'KOC' },
  { value: 'agency', label: 'Agency', short: 'Agency' },
  { value: 'supplier', label: 'Nhà cung cấp (NCC)', short: 'NCC' },
  { value: 'carrier', label: 'Vận chuyển (DVVC)', short: 'DVVC' },
  { value: 'customer', label: 'Khách sỉ', short: 'Khách sỉ' },
]

export const ROLE_LABEL: Record<string, string> = {
  owner: 'Owner', admin: 'Admin', manager: 'Manager (Quản lý)', accountant: 'Accountant (Kế toán)', viewer: 'Viewer (Chỉ xem)',
}

export const CODE_RE = /^[A-Za-z0-9._\-/]{1,60}$/
export const CODE_HINT = 'Chữ, số và . _ - / (tối đa 60 ký tự), tự động viết hoa.'
export const normCode = (s: string): string => s.toUpperCase().replace(/\s+/g, '')

let seq = 0
export const rowKey = (): string => `r${++seq}`
