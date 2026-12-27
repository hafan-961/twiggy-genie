// What the browser keeps for a group order. Some browsers refuse storage: then a reload asks again.

const read = (key: string) => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
function write(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    // Then it is only there until the page is closed.
  }
}

const LINK = 'twiggy-group-link'
/** The host's link. The server has only a hash of it, so it can't tell us again. `made` says which
 * link it is: another device may have made a newer one. */
export const keptLink = (made: string) => {
  const [when, link = ''] = (read(LINK) ?? '').split(' ')
  return Date.parse(when) === Date.parse(made) ? link : ''
}
export const keepLink = (made: string, link: string) => write(LINK, `${made} ${link}`)
export const forgetLink = () => write(LINK, null)

/** A friend's secret for the group of this link: it makes them the same guest after a reload. */
export const keptSecret = (link: string) => read(`twiggy-guest-${link}`) ?? ''
export const keepSecret = (link: string, secret: string) => write(`twiggy-guest-${link}`, secret)
