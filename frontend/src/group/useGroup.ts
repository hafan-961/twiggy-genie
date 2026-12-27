// The host's side of a group order: the link, and what friends have added.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api.ts'
import type { CartView } from '../types.ts'
import { forgetLink, keepLink, keptLink } from './kept.ts'
import type { GroupView } from './types.ts'

export type GroupControl = {
  view: GroupView | null // null: not sharing
  /** Empty if it was made on another device: the server can't show a link again. */
  url: string
  /** A link, or a new one in place of the old. Throws an ApiError. */
  share: () => Promise<void>
  stop: () => Promise<void>
  /** Who added a dish, besides the host: "Ravi 2, Meera 1". Empty if nobody did. */
  addedBy: (dishId: string) => string
}

/** `cart`: each time it has been looked at, the group is too, while there is one. */
export function useGroup(cart: CartView | null): GroupControl {
  const [view, setView] = useState<GroupView | null>(null)
  const [link, setLink] = useState('')
  const latest = useRef(0) // an older answer must not undo what was done since

  const show = useCallback((group: GroupView | null, made?: string) => {
    setView(group)
    setLink(group ? (made ?? keptLink(group.link_made_at)) : '')
  }, [])
  const look = useCallback(() => {
    const mine = ++latest.current
    api<GroupView | null>('/group').then(
      (group) => mine === latest.current && show(group),
      () => {}, // the cart says so if the server can't be reached
    )
  }, [show])
  useEffect(look, [look])

  const sharing = view !== null
  useEffect(() => {
    if (sharing) look()
  }, [cart, sharing, look])

  async function share() {
    const { link: made, group } = await api<{ link: string; group: GroupView }>('/group', {
      method: 'POST',
    })
    latest.current++
    keepLink(group.link_made_at, made)
    show(group, made)
  }
  async function stop() {
    await api('/group', { method: 'DELETE' })
    latest.current++
    forgetLink()
    show(null)
  }
  const addedBy = (dishId: string) =>
    (view?.friends ?? [])
      .map(({ name, items }) => ({ name, many: items.find((item) => item.dish_id === dishId) }))
      .filter(({ many }) => many)
      .map(({ name, many }) => `${name} ${many!.quantity}`)
      .join(', ')

  return { view, url: link && `${location.origin}/#/join/${link}`, share, stop, addedBy }
}
