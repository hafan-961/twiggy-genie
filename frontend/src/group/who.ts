/** The middle of a sentence. The server says "Your friend" if it doesn't know the host's name. */
export const asWho = (host: string) => (host === 'Your friend' ? 'your friend' : host)
