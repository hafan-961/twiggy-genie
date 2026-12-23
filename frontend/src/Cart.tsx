import { useEffect, useState } from 'react'
import { api, errorText } from './api.ts'
import type { CartView } from './types.ts'

// Reloads whenever `version` changes, i.e. after Genie touches the cart.
export default function Cart({ version }: { version: number }) {
  const [cart, setCart] = useState<CartView | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let current = true
    api<CartView>('/cart')
      .then((data) => current && setCart(data))
      .catch((problem) => current && setError(errorText(problem)))
    return () => {
      current = false
    }
  }, [version])

  async function setQuantity(dish_id: string, quantity: number) {
    setError('')
    try {
      const body = { dish_id, quantity, mode: 'set' }
      setCart(await api<CartView>('/cart/items', { method: 'POST', body }))
    } catch (problem) {
      setError(errorText(problem))
    }
  }

  return (
    <aside className="card h-fit space-y-3">
      <h2 className="font-semibold">Your cart</h2>
      {error && <p className="text-sm text-red-700">{error}</p>}
      {!cart?.items.length ? (
        <p className="text-sm text-stone-500">Empty for now.</p>
      ) : (
        <>
          <p className="text-sm text-stone-500">{cart.restaurant_name}</p>
          <ul className="space-y-2">
            {cart.items.map((item) => (
              <li key={item.dish_id} className="flex items-center justify-between gap-2 text-sm">
                <span>
                  {item.name}
                  <span className="block text-stone-500">₹{item.line_total}</span>
                </span>
                <span className="flex items-center gap-2">
                  <button
                    className="button-quiet"
                    aria-label={`One less ${item.name}`}
                    onClick={() => setQuantity(item.dish_id, item.quantity - 1)}
                  >
                    −
                  </button>
                  {item.quantity}
                  <button
                    className="button-quiet"
                    aria-label={`One more ${item.name}`}
                    disabled={item.quantity >= 50}
                    onClick={() => setQuantity(item.dish_id, item.quantity + 1)}
                  >
                    +
                  </button>
                </span>
              </li>
            ))}
          </ul>
          <p className="flex justify-between border-t border-stone-200 pt-2 font-semibold">
            <span>Total</span>
            <span>₹{cart.total}</span>
          </p>
          <p className="text-sm text-stone-500">About {cart.eta_minutes} minutes</p>
          {cart.warnings.map((warning) => (
            <p key={warning} className="rounded-lg bg-amber-50 p-2 text-sm text-amber-800">
              {warning}
            </p>
          ))}
        </>
      )}
      {cart && (
        <p className="border-t border-stone-200 pt-2 text-xs text-stone-500">
          {cart.limits.city} · {cart.limits.diet}
          {cart.limits.allergens.length > 0 && ` · avoiding ${cart.limits.allergens.join(', ')}`}
        </p>
      )}
    </aside>
  )
}
