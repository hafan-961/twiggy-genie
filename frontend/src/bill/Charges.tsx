// What makes up the total. Twiggy adds nothing to the price of the dishes (see CartView in
// app/core/schemas.py), so delivery is free and the total is the server's own.
import { rupees } from '../words.ts'

export default function Charges({ total }: { total: number }) {
  return (
    <>
      <dl className="charges">
        {[
          ['Item total', rupees(total)],
          ['Delivery fee', 'Free'],
        ].map(([what, amount]) => (
          <div key={what}>
            <dt>{what}</dt>
            <dd>{amount}</dd>
          </div>
        ))}
      </dl>
      <p className="total">
        To pay <b>{rupees(total)}</b>
      </p>
    </>
  )
}
