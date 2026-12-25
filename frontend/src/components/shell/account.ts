import type { Me } from '../../lib/types'
export { ROLE_LABEL } from '../master-model'

export const initialOf = (me: Me | null): string => (me?.full_name || me?.email || '?').trim().charAt(0).toUpperCase()
