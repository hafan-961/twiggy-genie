// Shapes the server sends (see app/core/schemas.py and app/agent/graph.py), and the chat's own.

/** What everyone is asked once, as it stands in the form. */
export type NewProfile = {
  name: string
  diet: string
  city: string
  allergens: string[]
  address: string // the first line
  address_line2: string // may be empty
  pin_code: string
  phone: string // 10 digits: the +91 stands in front of the field
  default_budget: string | number
}

export type Provider = 'google' | 'facebook' | 'x'

export type Profile = {
  id: number
  name: string // empty for an account from before it was asked
  email: string | null // Facebook and X don't always give one
  providers: Provider[] // what they log in with, besides a password
  diet: string
  city: string
  allergens: string[]
  address: string // the first line
  address_line2: string
  pin_code: string | null // empty for an account from before it was asked
  phone: string | null // the same
  /** What delivery times count from: an area the address names, or else the middle of the city.
   * Neither: a point given over the API. */
  area: string | null
  from_centre: boolean
  lat: number
  lng: number
  default_budget: number | null
}

/** Something Genie remembers from the chats: "You like paneer". */
export type Memory = { id: number; text: string }

/** What the login page has to show. `pending`: someone who came back from Google, Facebook or X, and
 * has no account that goes with it yet. */
export type LoginOptions = {
  providers: Provider[]
  pending: { provider: Provider; email: string | null; name: string; has_account: boolean } | null
}

export type VegType = 'veg' | 'egg' | 'nonveg'

export type Dish = {
  id: string
  name: string
  price: number
  veg_type: VegType
  spice_level: number
  jain_friendly: boolean
  allergens: string[]
  rating: number
  prep_minutes: number
  cuisine: string
  city: string
  distance_km: number
  closes_at: string | null
  eta_minutes: number | null
  restaurant_id: string
  restaurant_name: string
}

/** Dishes for the time of day or the weather. `title`: "It's raining in Mumbai". */
export type ForNow = {
  title: string | null // null: nothing special
  dish_ids: string[] // the best one first, each another kind of dish
  until: string | null // then the title may no longer be true
}

/** Dishes Genie offers. The last three go along when one is added, so that what was said in the
 * chat counts there too. `sort`: what comes first, if it isn't what suits them best. */
export type DishList = {
  heading: string
  ending: string
  dishes: Dish[]
  sort?: 'price' | 'eta_minutes' | 'rating' | null // not in chats from before 26 December 2026
  quantity: number
  exclude_allergens: string[]
  max_total: number | null
}

/** Restaurants to choose from. `dish`: their best one, for the picture. */
export type RestaurantList = {
  heading: string
  restaurants: {
    id: string
    name: string
    cuisine: string
    rating: number
    dish: string
    eta_minutes?: number // open ones
    closes_at?: string | null
    closed?: boolean
    opens_at?: string | null // closed ones, if known
  }[]
}

export type CartItem = {
  dish_id: string
  name: string
  restaurant_id: string
  restaurant_name: string
  quantity: number
  price: number
  line_total: number
  veg_type: VegType
  allergens: string[]
}

export type CartView = {
  items: CartItem[]
  total: number
  eta_minutes: number | null
  warnings: string[]
  requires: string[] // what needs a second yes
  limits: {
    city: string
    address: string
    diet: string
    allergens: string[] // from the profile, and said in the chat
    default_budget: number | null
    max_total: number | null // said in the chat: "under ₹300"
    ignored?: boolean // no limit for this order. Added here, from max_total
  }
}

export type CartChange = {
  dish_id: string
  quantity: number // the new number, 0 to remove
  exclude_allergens?: string[]
  max_total?: number | null
}

export type Status =
  | 'PLACED'
  | 'ACCEPTED'
  | 'PREPARING'
  | 'OUT_FOR_DELIVERY'
  | 'DELIVERED'
  | 'CANCELLED'

export type StatusChange = { status: Status; at: string }

export type Order = {
  order_id: number
  status: Status
  items: Pick<CartItem, 'dish_id' | 'name' | 'restaurant_name' | 'quantity' | 'price'>[]
  total: number
  address: string
  eta_minutes: number
  placed_at: string
  timeline: StatusChange[]
  seconds_to_delivery: number // on the demo's sped-up clock
  cancellable: boolean
}

export type ToolEvent = {
  type: 'tool'
  id: number
  name: string
  args: Record<string, unknown>
  status: 'running' | 'done' | 'error'
  summary?: string
  ms?: number // how long it took
}

export type ChatEvent =
  | ToolEvent
  | { type: 'start'; conversation_id: string }
  | { type: 'token'; text: string; language?: Language }
  | ({ type: 'dishes' } & DishList) // the next token is the same list as text
  | ({ type: 'restaurants' } & RestaurantList) // and here too
  | { type: 'cart' }
  | { type: 'memory' } // Genie learned or forgot something. An allergy goes into the profile.
  | { type: 'order'; order_id: number }
  | {
      type: 'done'
      awaiting_confirmation: boolean
      yes_or_no: boolean
      diet?: string | null // asked for in this chat, on top of the profile's
      avoid?: string[] // and the allergies said in it
      usage: Record<string, { calls: number }> // by model
    }
  | { type: 'error'; code: string; message: string; language?: Language }

/** What Genie answered in. Hinglish is Hindi in English letters. */
export type Language = 'Hindi' | 'Hinglish'

/** What went wrong, and why. */
export type Problem = { title: string; text: string }

/** One piece of a reply. The bill itself is never in the chat: that only points to it. */
export type Part =
  | { kind: 'text'; text: string }
  | { kind: 'dishes'; list: DishList }
  | { kind: 'restaurants'; list: RestaurantList }
  | { kind: 'bill'; notes: string[] } // notes: anything unusual about the order

export type GenieMessage = {
  role: 'genie'
  parts: Part[]
  tools: ToolEvent[]
  ai?: Record<string, number> // how often each model was asked. Known at the end
  order?: number // the order this reply placed, tracked or cancelled
  language?: Language // not there for English
  problem?: Problem & { again: string } // again: what to send to try once more
}

export type Message =
  | { role: 'user'; text: string }
  | GenieMessage
  | { role: 'order'; id: number; restaurant: string; steps: StatusChange[] } // live updates

/** What the bill waits for. An order over budget or ₹2,000 needs a second yes. */
export type Waiting = null | 'yes' | 'second yes'
