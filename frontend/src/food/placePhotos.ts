// The photo of each restaurant. It goes by the name, as "Sweet Corner" makes people expect a sweet,
// and by the menu if the name says nothing. The photos are those of the dishes, so this is only a
// picture: what a restaurant sells is said next to it. No two in a city have the same one.
import { createContext } from 'react'

/** Of the person who looks: those who don't eat meat aren't shown any. */
export const Diet = createContext('')

/** The dish on the photo. "fallback": for a restaurant that isn't in the list below. */
export function photoOf(id: string, diet: string, fallback: string) {
  const [first, vegetarian = first] = PHOTOS[id] ?? [fallback]
  return diet === 'nonveg' ? first : vegetarian
}

// The second one is the vegetarian one, where the first has meat, fish or egg.
const PHOTOS: Record<string, [photo: string, vegetarian?: string]> = {
  // Bengaluru
  R001: ['Sprouts Chaat'], // Chaat Hub 1
  R007: ['Rava Dosa'], // Dosa Junction 7
  R013: ['Rogan Josh', 'Kadai Paneer'], // Spice Junction 13
  R019: ['Kung Pao Chicken', 'Schezwan Fried Rice'], // Royal Co 19
  R025: ['Mysore Masala Dosa'], // Dosa Co 25
  R031: ['Hyderabadi Chicken Biryani', 'Veg Dum Biryani'], // Biryani Express 31
  R037: ['Pani Puri'], // Urban Co 37
  R043: ['Grilled Chicken Bowl', 'Paneer Tikka Salad'], // Grill Co 43
  R049: ['Bhel Puri'], // Chaat House 49
  R055: ['Chocolate Brownie', 'Fruit Custard'], // Desi Cafe 55
  R061: ['Dabeli'], // Royal Darbar 61
  R067: ['Veg Hakka Noodles'], // Dragon Hub 67
  R073: ['Butter Chicken', 'Aloo Paratha'], // Tadka Cafe 73
  R079: ['Chettinad Chicken', 'Paneer Butter Masala'], // Spice Kitchen 79
  R085: ['Rasmalai'], // Sweet Corner 85
  R091: ['Gulab Jamun'], // Sweet Junction 91
  R097: ['Masala Dosa'], // Dosa Junction 97
  R103: ['Quinoa Salad'], // Green Cafe 103
  R109: ['Chicken Kathi Roll', 'Pav Bhaji'], // Urban Junction 109
  R115: ['Egg Fried Rice', 'Chilli Paneer'], // Urban Point 115
  // Mumbai
  R002: ['Stuffed Dosa'], // Dosa Express 2
  R008: ['Cheese Dosa'], // Dosa Cafe 8
  R014: ['Sprouts Chaat'], // Urban Kitchen 14
  R020: ['Quinoa Salad'], // Green House 20
  R026: ['Rava Upma'], // Urban Co 26
  R032: ['Rava Dosa'], // Dosa Point 32
  R038: ['Mysore Masala Dosa'], // Dosa Point 38
  R044: ['Dabeli'], // Chaat Corner 44
  R050: ['Chettinad Chicken', 'Kadai Paneer'], // Spice Point 50
  R056: ['Crab Masala', 'Veg Thali (Coastal)'], // Tadka Cafe 56
  R062: ['Veg Hakka Noodles'], // Dragon Point 62
  R068: ['Paneer Butter Masala'], // Masala Cafe 68
  R074: ['Medu Vada'], // Desi Kitchen 74
  R080: ['Gulab Jamun'], // Sweet Point 80
  R086: ['Millet Khichdi'], // Tadka Co 86
  R092: ['Bhel Puri'], // Chaat Darbar 92
  R098: ['Masala Dosa'], // Dosa Junction 98
  R104: ['Pani Puri'], // Chaat Express 104
  R110: ['Grilled Chicken Bowl', 'Paneer Tikka Salad'], // Urban Darbar 110
  R116: ['Idli Sambar'], // Tiffin Co 116
  // Delhi
  R003: ['Veg Manchurian'], // Royal Point 3
  R009: ['Schezwan Fried Rice'], // Dragon Express 9
  R015: ['Prawn Curry', 'Paneer Butter Masala'], // Spice Kitchen 15
  R021: ['Rava Dosa'], // Dosa Cafe 21
  R027: ['Fruit Custard'], // Sweet House 27
  R033: ['Butter Chicken', 'Aloo Paratha'], // Tadka Express 33
  R039: ['Chocolate Brownie', 'Peanut Chikki'], // Sweet Kitchen 39
  R045: ['Pani Puri'], // Chaat Corner 45
  R051: ['Mysore Masala Dosa'], // Dosa Junction 51
  R057: ['Paneer Tikka Salad'], // Tadka Co 57
  R063: ['Idli Sambar'], // Tiffin Darbar 63
  R069: ['Kung Pao Chicken', 'Chilli Paneer'], // Dragon Kitchen 69
  R075: ['Veg Thali (Coastal)'], // Coastal Corner 75
  R081: ['Rasmalai'], // Sweet Kitchen 81
  R087: ['Masala Dosa'], // Dosa Co 87
  R093: ['Hyderabadi Chicken Biryani', 'Veg Dum Biryani'], // Biryani Express 93
  R099: ['Fish Fry', 'Lemon Rice'], // Coastal Co 99
  R105: ['Rogan Josh', 'Kadai Paneer'], // Spice Junction 105
  R111: ['Gulab Jamun'], // Sweet Co 111
  R117: ['Veg Hakka Noodles'], // Dragon Corner 117
  // Hyderabad
  R004: ['Egg Biryani', 'Chole Bhature'], // Royal Corner 4
  R010: ['Rava Upma'], // Tiffin Hub 10
  R016: ['Prawn Curry', 'Aloo Paratha'], // Spice Kitchen 16
  R022: ['Medu Vada'], // Tiffin Express 22
  R028: ['Veg Dum Biryani'], // Urban Express 28
  R034: ['Pani Puri'], // Chaat Darbar 34
  R040: ['Gulab Jamun'], // Sweet Express 40
  R046: ['Paneer Tikka Salad'], // Royal Kitchen 46
  R052: ['Paneer Biryani'], // Urban Junction 52
  R058: ['Masala Dosa'], // Dosa Darbar 58
  R064: ['Rogan Josh', 'Dal Makhani'], // Spice House 64
  R070: ['Mutton Biryani', 'Lemon Rice'], // Biryani Hub 70
  R076: ['Idli Sambar'], // Tiffin Express 76
  R082: ['Quinoa Salad'], // Green Hub 82
  R088: ['Crab Masala', 'Chilli Paneer'], // Masala Express 88
  R094: ['Chettinad Chicken', 'Kadai Paneer'], // Spice House 94
  R100: ['Paneer Butter Masala'], // Masala Point 100
  R106: ['Millet Khichdi'], // Tadka House 106
  R112: ['Veg Thali (Coastal)'], // Coastal Corner 112
  R118: ['Hyderabadi Chicken Biryani', 'Jeera Rice'], // Biryani Corner 118
  // Pune
  R005: ['Vada Pav'], // Tadka Junction 5
  R011: ['Veg Manchurian'], // Desi Darbar 11
  R017: ['Kadai Paneer'], // Masala Kitchen 17
  R023: ['Pani Puri'], // Chaat Point 23
  R029: ['Idli Sambar'], // Tadka Junction 29
  R035: ['Cheese Dosa'], // Dosa Point 35
  R041: ['Rava Dosa'], // Dosa House 41
  R047: ['Prawn Curry', 'Lemon Rice'], // Coastal Point 47
  R053: ['Mysore Masala Dosa'], // Dosa Cafe 53
  R059: ['Grilled Chicken Bowl', 'Paneer Tikka Salad'], // Grill Cafe 59
  R065: ['Butter Chicken', 'Aloo Paratha'], // Desi Darbar 65
  R071: ['Medu Vada'], // Tiffin Cafe 71
  R077: ['Quinoa Salad'], // Green Cafe 77
  R083: ['Veg Hakka Noodles'], // Dragon Point 83
  R089: ['Rogan Josh', 'Chilli Paneer'], // Spice Express 89
  R095: ['Chocolate Brownie', 'Fruit Custard'], // Urban Express 95
  R101: ['Masala Dosa'], // Dosa Darbar 101
  R107: ['Paneer Butter Masala'], // Masala Express 107
  R113: ['Veg Thali (Coastal)'], // Coastal Kitchen 113
  R119: ['Rasmalai'], // Urban Kitchen 119
  // Chennai
  R006: ['Rasmalai'], // Sweet House 6
  R012: ['Paneer Biryani'], // Desi House 12
  R018: ['Chettinad Chicken', 'Masala Dosa'], // Masala Junction 18
  R024: ['Fish Fry', 'Chole Bhature'], // Urban Darbar 24
  R030: ['Quinoa Salad'], // Green Express 30
  R036: ['Gulab Jamun'], // Sweet Kitchen 36
  R042: ['Veg Dum Biryani'], // Biryani Co 42
  R048: ['Pani Puri'], // Chaat House 48
  R054: ['Medu Vada'], // Tiffin Corner 54
  R060: ['Crab Masala', 'Kadai Paneer'], // Masala House 60
  R066: ['Veg Hakka Noodles'], // Dragon Hub 66
  R072: ['Mutton Biryani', 'Jeera Rice'], // Biryani Cafe 72
  R078: ['Paneer Butter Masala'], // Tadka Junction 78
  R084: ['Egg Biryani', 'Aloo Paratha'], // Tadka Point 84
  R090: ['Idli Sambar'], // Tiffin Junction 90
  R096: ['Hyderabadi Chicken Biryani', 'Dal Makhani'], // Biryani Hub 96
  R102: ['Prawn Curry', 'Lemon Rice'], // Coastal Express 102
  R108: ['Grilled Chicken Bowl', 'Paneer Tikka Salad'], // Grill Darbar 108
  R114: ['Veg Thali (Coastal)'], // Coastal Point 114
  R120: ['Chilli Paneer'], // Urban Point 120
}
