/**
 * A half-filled new order, kept in this browser tab while the person goes to add a product and comes back.
 * It is only a local copy: nothing is saved on the server until they press save on the order itself.
 */
const KEY = 'comsflow.production.order-draft'

export interface OrderDraft {
  code: string; orderedAt: string; supplier: string; delivery: string; requestedBy: string; status: string; notes: string
  groups: unknown[]; savedAt: number
}

export function keepOrderDraft(d: Omit<OrderDraft, 'savedAt'>) {
  try { sessionStorage.setItem(KEY, JSON.stringify({ ...d, savedAt: Date.now() })) } catch { /* storage blocked: the form simply starts empty on return */ }
}

export function readOrderDraft(): OrderDraft | null {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as OrderDraft | null
    return v && Array.isArray(v.groups) && Date.now() - v.savedAt < 6 * 3600_000 ? v : null
  } catch { return null }
}

export function dropOrderDraft() {
  try { sessionStorage.removeItem(KEY) } catch { /* ignore */ }
}
