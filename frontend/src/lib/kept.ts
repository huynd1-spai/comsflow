import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { useLocation } from 'react-router-dom'
import { session } from './api'

const PREFIX = 'comsflow.kept.'

/**
 * `useState` for the search, filters, tab and page of a screen: the value is remembered for this browser tab, per
 * workspace and screen, so leaving (for a detail page, another function) and coming back shows the same list.
 * `fromLink` is a value carried by the address that opened the screen; when present it wins over memory.
 * Only for screen state. Never for form fields or anything that is about to be saved.
 */
export function useKept<T>(name: string, initial: T | (() => T), fromLink?: T | null): [T, Dispatch<SetStateAction<T>>] {
  const { pathname } = useLocation()
  const [key] = useState(() => `${PREFIX}${session.workspace ?? ''}.${pathname}.${name}`)
  const [value, setValue] = useState<T>(() => {
    if (fromLink !== undefined && fromLink !== null && fromLink !== '') return fromLink
    try {
      const raw = sessionStorage.getItem(key)
      if (raw !== null) return JSON.parse(raw) as T
    } catch { /* unreadable: start fresh */ }
    return typeof initial === 'function' ? (initial as () => T)() : initial
  })
  useEffect(() => { try { sessionStorage.setItem(key, JSON.stringify(value)) } catch { /* storage blocked */ } }, [key, value])
  return [value, setValue]
}

/** Signing out must not leave the previous person's searches behind. */
export function forgetScreenState() {
  try {
    Object.keys(sessionStorage).filter((k) => k.startsWith(PREFIX) || k.startsWith('comsflow.list.')).forEach((k) => sessionStorage.removeItem(k))
  } catch { /* storage blocked */ }
}
