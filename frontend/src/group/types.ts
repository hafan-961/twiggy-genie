// Shapes the server sends for group orders (see the end of app/core/schemas.py).
import type { Dish, VegType } from '../types.ts'

/** What the host sees. */
export type GroupView = {
  link_made_at: string
  expires_at: string
  room_for: number
  friends: { name: string; done: boolean; items: { dish_id: string; name: string; quantity: number }[] }[]
}

export type Invitation = { host: string; city: string }

export type WhoAdded = { name: string; quantity: number; you: boolean }

export type GroupLine = {
  dish_id: string
  name: string
  restaurant_name: string
  price: number
  quantity: number
  mine: number
  added_by: WhoAdded[]
}

/** What a friend sees. */
export type GuestView = {
  host: string
  city: string
  name: string
  done: boolean // they said that they have chosen
  expires_at: string
  items: GroupLine[]
}

/** The server leaves out how far it is and how long it takes: that would tell friends where the
 * host lives. */
export type GroupDish = Omit<Dish, 'distance_km' | 'eta_minutes' | 'veg_type'> & {
  veg_type: VegType
}
