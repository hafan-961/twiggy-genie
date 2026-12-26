// What the web app itself says next to a reply in Hindi or Hinglish. The server writes the replies.
import type { Language, Problem, Status } from './types.ts'

type Words = {
  yes: string
  no: string
  and: string
  rupees: string
  rated: string
  tryAgain: string
  /** Next to the bill on the screen, and read aloud. */
  billHere: string
  billReady: string
  /** Finds the total and the minutes in a preview, and says them. */
  total: RegExp
  itCosts: (total: string, minutes: string) => string
  sayYes: string
  found: (count: number, names: string) => string
  price: (dish: string, price: number) => string
  others: (count: number) => string
  whichOne: string
  thisOne: string
  showMenu: (restaurant: string) => string
  news: (status: Status, restaurant: string, id: number) => string
  problems: Record<string, Problem>
  dropped: Problem
}

const both = (restaurants: string, and: string) =>
  restaurants.replace(/ and (?!.* and )/, ` ${and} `)

export const HINDI: Record<Language, Words> = {
  Hindi: {
    yes: 'हाँ',
    no: 'नहीं',
    and: 'और',
    rupees: 'रुपये',
    rated: 'रेटिंग',
    tryAgain: 'फिर कोशिश कीजिए',
    billHere: 'आपका बिल तैयार है। वहाँ कन्फर्म कीजिए, या बस हाँ कहिए।',
    billReady: 'आपका बिल तैयार है।',
    total: /कुल (Rs \d+), (लगभग \d+ मिनट)/,
    itCosts: (total, minutes) => `कुल ${total}, ${minutes}।`,
    sayYes: 'ऑर्डर देने के लिए हाँ कहिए।',
    found: (count, names) => `${count} रेस्टोरेंट मिले, जैसे ${names}।`,
    price: (dish, price) => `${dish} Rs ${price} में`,
    others: (count) => `और ${count} डिश स्क्रीन पर हैं।`,
    whichOne: 'आपको कौन सा चाहिए?',
    thisOne: 'क्या यह चाहिए?',
    showMenu: (restaurant) => `${restaurant} का मेन्यू दिखाओ`,
    news: (status, restaurant, id) =>
      ({
        PLACED: `ऑर्डर ${id} हो गया है।`,
        ACCEPTED: `${both(restaurant, 'और')} ने आपका ऑर्डर ले लिया है।`,
        PREPARING: 'आपका खाना बन रहा है।',
        OUT_FOR_DELIVERY: 'ऑर्डर रास्ते में है।',
        DELIVERED: 'खाना पहुँच गया। मज़े से खाइए!',
        CANCELLED: `ऑर्डर ${id} रद्द हो गया है। कुछ नहीं आएगा।`,
      })[status],
    problems: {
      MODEL_BUSY: {
        title: 'जिनी अभी जवाब नहीं दे पा रहा',
        text: 'इसके पीछे के AI मॉडल व्यस्त हैं। आपका कार्ट सुरक्षित है।',
      },
      TURN_FAILED: {
        title: 'यह नहीं हो पाया',
        text: 'हमारी तरफ़ कुछ गड़बड़ हुई। आपका कार्ट वैसा ही है।',
      },
      SERVER_DOWN: {
        title: 'Twiggy जवाब नहीं दे रहा',
        text: 'गड़बड़ हमारे सर्वर में है। एक मिनट बाद फिर कोशिश कीजिए।',
      },
      RATE_LIMITED: {
        title: 'एक साथ बहुत सारे संदेश आ गए',
        text: 'एक मिनट रुकिए, फिर कोशिश कीजिए।',
      },
    },
    dropped: {
      title: 'कनेक्शन टूट गया',
      text: 'अपना इंटरनेट और कार्ट देखिए, फिर कोशिश कीजिए।',
    },
  },
  Hinglish: {
    yes: 'Haan',
    no: 'Nahi',
    and: 'aur',
    rupees: 'rupaye',
    rated: 'rating',
    tryAgain: 'Phir koshish kijiye',
    billHere: 'Aapka bill taiyaar hai. Wahan confirm kijiye, ya bas haan kahiye.',
    billReady: 'Aapka bill taiyaar hai.',
    total: /Kul (Rs \d+), (lagbhag \d+ minute)/,
    itCosts: (total, minutes) => `Kul ${total}, ${minutes}.`,
    sayYes: 'Order dene ke liye haan kahiye.',
    found: (count, names) => `${count} restaurant mile, jaise ${names}.`,
    price: (dish, price) => `${dish} Rs ${price} mein`,
    others: (count) => `Aur ${count} dish screen par hain.`,
    whichOne: 'Aapko kaun sa chahiye?',
    thisOne: 'Kya yeh chahiye?',
    showMenu: (restaurant) => `${restaurant} ka menu dikhao`,
    news: (status, restaurant, id) =>
      ({
        PLACED: `Order ${id} ho gaya hai.`,
        ACCEPTED: `${both(restaurant, 'aur')} ne aapka order le liya hai.`,
        PREPARING: 'Aapka khana ban raha hai.',
        OUT_FOR_DELIVERY: 'Order raaste mein hai.',
        DELIVERED: 'Khana pahunch gaya. Maze se khaiye!',
        CANCELLED: `Order ${id} cancel ho gaya hai. Kuch nahi aayega.`,
      })[status],
    problems: {
      MODEL_BUSY: {
        title: 'Genie abhi jawab nahi de pa raha',
        text: 'Iske peeche ke AI model busy hain. Aapka cart safe hai.',
      },
      TURN_FAILED: {
        title: 'Yeh nahi ho paaya',
        text: 'Hamari taraf kuch gadbad hui. Aapka cart waisa hi hai.',
      },
      SERVER_DOWN: {
        title: 'Twiggy jawab nahi de raha',
        text: 'Gadbad hamare server mein hai. Ek minute baad phir koshish kijiye.',
      },
      RATE_LIMITED: {
        title: 'Ek saath bahut saare message aa gaye',
        text: 'Ek minute rukiye, phir koshish kijiye.',
      },
    },
    dropped: {
      title: 'Connection toot gaya',
      text: 'Apna internet aur cart dekhiye, phir koshish kijiye.',
    },
  },
}
