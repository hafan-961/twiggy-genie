// "Show 4 more" under a list of dishes, and "Show less" once they are there.
import { useRef, type RefObject } from 'react'
import { Button } from '../parts.tsx'
import { toFirstNew } from './rows.ts'

type Props = {
  list: RefObject<HTMLUListElement | null>
  few: number
  many: number
  open: boolean
  onOpen: (open: boolean) => void
}

export default function More({ list, few, many, open, onOpen }: Props) {
  const box = useRef<HTMLDivElement>(null)
  function toggle() {
    onOpen(!open)
    if (!open) toFirstNew(list, few)
    // The list above got shorter, so the button is now higher up, out of sight.
    else requestAnimationFrame(() => box.current?.scrollIntoView({ block: 'center' }))
  }
  return (
    <div className="more" ref={box}>
      <Button aria-expanded={open} onClick={toggle}>
        {open ? 'Show less' : `Show ${many - few} more`}
      </Button>
    </div>
  )
}
