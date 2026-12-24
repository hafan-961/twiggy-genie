// A photo of the kind of dish. It is not the restaurant's own plate: the dataset has no photos.
// Where the photos come from: public/dishes/CREDITS.md.

/** "Veg Thali (Coastal)" is at /dishes/veg-thali-coastal.webp */
const file = (dish: string) =>
  dish
    .toLowerCase()
    .replace(/[^a-z]+/g, '-')
    .replace(/^-|-$/g, '')

/** Next to the name, which says it in words. So screen readers skip it. */
export default function Picture({ dish }: { dish: string }) {
  return (
    <img className="picture" src={`/dishes/${file(dish)}.webp`} alt="" loading="lazy" />
  )
}
