// Cost structures (Giá vốn theo phân loại): API shapes, form <-> structure conversion and the SRS example templates.

export type PriceMode = 'fixed' | 'components'
export type QuantityMode = 'sale-unit' | 'sku-shirts'

export interface VariantDto {
  key: string
  name?: string
  unit?: string
  aliases?: string[]
  price_mode?: PriceMode
  amount?: number
  components?: { key: string; qty: number }[]
  shirts?: number
  pants?: number
  other?: number
  quantity_mode?: QuantityMode
}

export interface LegacyPolicy { enabled?: boolean; price_per_shirt?: number; variant_key?: string; allowed_words?: string[] }
export interface StructureDto { variants: VariantDto[]; legacy_policy?: LegacyPolicy }
export interface StructureRow { parent_code: string; name: string; structure: StructureDto; updated_at?: string }
export interface UnitCostRow { key: string; cost: number; note: string }

export interface CostResolveResult {
  status: 'ok' | 'review'
  reason: string
  variant_key: string | null
  policy: string | null
  unit_cost: number | null
  total_cost: number | null
  shirts: number
  pants: number
  other: number
}

export const SAMPLE_MIU25: StructureDto = {
  variants: [
    { key: 'AO', name: 'Áo', unit: 'áo', aliases: ['áo lẻ', 'lẻ áo'], amount: 49000, shirts: 1 },
    { key: 'QUAN', name: 'Quần', unit: 'quần', aliases: ['quần lẻ', 'lẻ quần'], amount: 66000, pants: 1 },
    { key: 'SET', name: 'Set bộ', unit: 'bộ', aliases: ['set bộ', 'bộ'], price_mode: 'components', components: [{ key: 'AO', qty: 1 }, { key: 'QUAN', qty: 1 }] },
  ],
}
export const SAMPLE_MIU68: StructureDto = {
  variants: [
    { key: 'COC', name: 'Cộc tay', aliases: ['cộc tay'], amount: 34000, shirts: 1, quantity_mode: 'sku-shirts' },
    { key: 'DAI', name: 'Dài tay', aliases: ['dài tay'], amount: 40000, shirts: 1, quantity_mode: 'sku-shirts' },
  ],
  legacy_policy: { enabled: true, price_per_shirt: 34000, variant_key: 'COC' },
}

// ---------------------------------------------------------------- form state

let seq = 0
const uid = () => `v${++seq}`

export interface VariantForm {
  uid: string
  key: string
  name: string
  unit: string
  aliases: string // comma separated
  price_mode: PriceMode
  amount: string
  shirts: string
  pants: string
  other: string
  quantity_mode: QuantityMode
  components: { uid: string; key: string; qty: string }[]
}

export interface StructureForm {
  parent_code: string
  name: string
  variants: VariantForm[]
  lp_present: boolean
  lp_enabled: boolean
  lp_price: string
  lp_variant: string
  lp_extra: Record<string, unknown>
}

export const blankVariant = (): VariantForm => ({
  uid: uid(), key: '', name: '', unit: '', aliases: '', price_mode: 'fixed', amount: '', shirts: '1', pants: '0', other: '0', quantity_mode: 'sale-unit', components: [],
})

const s = (n: number | undefined | null) => (n == null ? '' : String(n))

export function fromStructure(parentCode: string, name: string, st: StructureDto | null): StructureForm {
  const variants = (st?.variants ?? []).map<VariantForm>((v) => ({
    uid: uid(), key: v.key ?? '', name: v.name ?? '', unit: v.unit ?? '', aliases: (v.aliases ?? []).join(', '),
    price_mode: v.price_mode === 'components' ? 'components' : 'fixed', amount: s(v.amount), shirts: String(v.shirts ?? 0), pants: String(v.pants ?? 0), other: String(v.other ?? 0),
    quantity_mode: v.quantity_mode === 'sku-shirts' ? 'sku-shirts' : 'sale-unit',
    components: (v.components ?? []).map((c) => ({ uid: uid(), key: c.key, qty: String(c.qty ?? 1) })),
  }))
  const lp = st?.legacy_policy
  const { enabled: _e, price_per_shirt: _p, variant_key: _k, ...extra } = lp ?? {}
  void _e; void _p; void _k
  return {
    parent_code: parentCode, name, variants: variants.length ? variants : [blankVariant()],
    lp_present: !!lp, lp_enabled: !!lp?.enabled, lp_price: s(lp?.price_per_shirt), lp_variant: lp?.variant_key ?? '', lp_extra: extra,
  }
}

const int = (v: string) => { const n = Number(v); return v.trim() === '' || Number.isNaN(n) ? 0 : Math.round(n) }

export function toStructure(f: StructureForm): StructureDto {
  const variants = f.variants.map<VariantDto>((v) => {
    const base: VariantDto = {
      key: v.key.trim(), name: v.name.trim(), unit: v.unit.trim(), price_mode: v.price_mode, quantity_mode: v.quantity_mode,
      aliases: v.aliases.split(/[,;\n]/).map((a) => a.trim()).filter(Boolean),
    }
    if (v.price_mode === 'components') return { ...base, components: v.components.map((c) => ({ key: c.key.trim(), qty: int(c.qty) })) }
    if (v.quantity_mode === 'sku-shirts') return { ...base, amount: int(v.amount), shirts: 1, pants: 0, other: 0 }
    return { ...base, amount: int(v.amount), shirts: int(v.shirts), pants: int(v.pants), other: int(v.other) }
  })
  const out: StructureDto = { variants }
  if (f.lp_present || f.lp_enabled) {
    out.legacy_policy = { ...f.lp_extra, enabled: f.lp_enabled, price_per_shirt: int(f.lp_price), variant_key: f.lp_variant.trim() }
  }
  return out
}
