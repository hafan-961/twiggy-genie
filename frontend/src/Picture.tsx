// A photo of the kind of dish. It is not the restaurant's own plate: the dataset has no photos.
// Where the photos come from: public/dishes/CREDITS.md.
import { slug } from './words.ts'

/** Browsers keep the old photos for days. Raise this when a photo changes under the same name. */
const PHOTOS = 3

/** Next to the name, which says it in words. So screen readers skip it. */
export default function Picture({ dish }: { dish: string }) {
  return (
    <img className="picture" src={`/dishes/${slug(dish)}.webp?v=${PHOTOS}`} alt="" loading="lazy" />
  )
}
