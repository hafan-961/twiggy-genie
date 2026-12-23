// Shapes the server sends. See app/core/schemas.py.

export type FoodValues = {
  diet: string
  city: string
  allergens: string[]
  address: string
  default_budget: string | number
}

export type Profile = {
  email: string
  diet: string
  city: string
  allergens: string[]
  address: string
  default_budget: number | null
}

export type CartView = {
  restaurant_name: string | null
  items: { dish_id: string; name: string; quantity: number; line_total: number }[]
  total: number
  eta_minutes: number | null
  warnings: string[]
  limits: { city: string; diet: string; allergens: string[] }
}

export type Order = {
  order_id: number
  status: string
  restaurant_name: string
  status_note: string | null
}

export type ToolEvent = {
  type: 'tool'
  id: number
  name: string
  args: Record<string, unknown>
  status: 'running' | 'done' | 'error'
  summary?: string
}

export type ChatEvent =
  | ToolEvent
  | { type: 'start'; conversation_id: string }
  | { type: 'token'; text: string }
  | { type: 'cart' }
  | { type: 'order'; order_id: number }
  | { type: 'done'; awaiting_confirmation: boolean }
  | { type: 'error'; code: string; message: string }

export type Message = {
  role: 'user' | 'genie'
  text: string
  tools: ToolEvent[]
  order?: number // the order this reply placed, tracked or cancelled
  error?: string
}
