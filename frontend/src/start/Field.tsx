// A label with its input. A hint, or what is wrong with it, stands below and is read out as well.
import { useState, type InputHTMLAttributes, type ReactNode } from 'react'
import { Button } from '../parts.tsx'

type FieldProps = InputHTMLAttributes<HTMLInputElement> & {
  name: string
  label: ReactNode
  hint?: string
  error?: string
  children?: ReactNode // what else is in the box: "₹", or a button
}

export function Field({ name, label, hint, error, children, ...input }: FieldProps) {
  const note = error || hint
  return (
    <div>
      <label className="ask" htmlFor={name}>
        {label}
      </label>
      <div className="around">
        <input
          {...input}
          id={name}
          name={name}
          className="field"
          aria-invalid={error ? true : undefined}
          aria-describedby={note ? `${name}-note` : undefined}
        />
        {children}
      </div>
      {note && (
        <p id={`${name}-note`} className={error ? 'wrong' : 'hint'}>
          {note}
        </p>
      )}
    </div>
  )
}

export function PasswordField(props: Omit<FieldProps, 'name' | 'label' | 'children'>) {
  const [shown, setShown] = useState(false)
  return (
    <Field
      {...props}
      name="password"
      label="Password"
      type={shown ? 'text' : 'password'}
      autoCapitalize="none"
      spellCheck={false}
      maxLength={128}
    >
      <Button kind="quiet" onClick={() => setShown(!shown)}>
        <span>
          {shown ? 'Hide' : 'Show'}
          <span className="sr-only"> the password</span>
        </span>
      </Button>
    </Field>
  )
}
