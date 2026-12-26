// What Genie remembers from the chats, as part of the profile. Here you can make it forget.
import { useEffect, useRef, useState } from 'react'
import { api, problemOf } from '../api.ts'
import { Button, Icon, Notice } from '../parts.tsx'
import type { Memory, Problem } from '../types.ts'

export default function Memories() {
  const [memories, setMemories] = useState<Memory[] | null>(null) // null until they have loaded
  const [problem, setProblem] = useState<Problem | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    api<Memory[]>('/memories').then(setMemories, (error) => setProblem(problemOf(error)))
  }, [])

  /** One of them, or all. */
  async function forget(id?: number) {
    setProblem(null)
    try {
      await api(id === undefined ? '/memories' : `/memories/${id}`, { method: 'DELETE' })
      setMemories((all) => all && all.filter((memory) => id !== undefined && memory.id !== id))
      heading.current?.focus() // the button that was used is gone
    } catch (error) {
      setProblem(problemOf(error))
    }
  }

  return (
    <section aria-labelledby="memories">
      <h3 id="memories" ref={heading} tabIndex={-1}>
        What Genie remembers
      </h3>
      {memories?.length === 0 && (
        <p>Nothing yet. Tell Genie what you like, such as “I love paneer”, and it goes by that.</p>
      )}
      {memories && memories.length > 0 && (
        <>
          <p>You said this in the chat. Genie goes by it when it picks dishes for you.</p>
          <ul className="memories">
            {memories.map(({ id, text }) => (
              <li key={id}>
                <button type="button" title="Forget this" onClick={() => forget(id)}>
                  <span className="sr-only">Forget: </span>
                  {text}
                  <Icon name="cross" size={12} />
                </button>
              </li>
            ))}
          </ul>
          {memories.length > 1 && (
            <Button kind="quiet" className="out" onClick={() => forget()}>
              Forget all of this
            </Button>
          )}
        </>
      )}
      {problem && (
        <div role="alert">
          <Notice {...problem} />
        </div>
      )}
    </section>
  )
}
