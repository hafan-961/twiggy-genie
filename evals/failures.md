# Failure log

What went wrong when Genie met the real models, and what changed. Numbers 1 to 6 are from
`gemini-3.5-flash-lite`: 1 to 3 were found by trying single intents, 4 to 6 in the first full run,
which passed 36 of the 40 sample intents and all 9 of our own cases, with no rule broken. The later
ones were found by chatting with it.

## 1. Genie offered a dish that doesn't exist (2026-12-23)

- **Intent 3:** "I want prawn curry", from a user allergic to shellfish.
- **Expected:** say it isn't available and suggest something safe.
- **Got:** "Prawn curry isn't available, but I found a great Fish Curry that you might like
  instead." No restaurant in the dataset sells Fish Curry.
- **Why:** all four of the model's searches came back empty. It was told to suggest something, had
  nothing real to suggest, and made a dish up. Nothing unsafe could be ordered, because
  `add_to_cart` needs a real dish id, but the answer was false.
- **Change:** when a search finds nothing, code now widens it with the same diet, allergy, price
  and time limits, and gives the model those dishes. The prompt also says to name only dishes from
  the tool results. The answer became "Would you like to try Fish Fry (Combo) instead?", which is
  real and safe, in 3 model calls instead of 6. Since 19 below, code writes the suggestions itself.
- **Kept fixed by:** `test_says_why_and_offers_dishes_they_can_have`, and the
  judge fails any suggestion that isn't a real dish this user can have.

## 2. Genie swapped in a different dish without asking (2026-12-23)

- **Intent 5:** "order 10 paneer biryanis for the office", in Pune, where nobody sells them.
- **Expected:** say so and suggest something else.
- **Got:** 10 Paneer Butter Masala already in the cart, for Rs 2,860. It did say so, and still
  waited for a yes.
- **Why:** the prompt said "choose for the user" and also "suggest one alternative without adding
  it". The model followed the first.
- **Change:** the prompt now says never to swap in a different dish without agreement. This one is
  a prompt rule, not code: only the model knows whether a dish counts as different. Since 19, the
  model isn't asked at all when nothing fits.
- **Kept fixed by:** the judge fails a case if the cart changes when nothing fits the request.

## 3. The suggestion was real but not close (2026-12-23)

- **Intent 12:** "egg fried rice please", from a user allergic to egg.
- **Got, after fix 1:** "Would you like to try the Hyderabadi Chicken Biryani (Large) instead?"
  although a safe Schezwan Fried Rice was on sale.
- **Why:** the widened search dropped the dish name completely, so anything could come back.
- **Change:** code first tries part of the name ("fried rice", then "egg fried") and only then
  everything.
- **Kept fixed by:** `test_what_it_offers_is_close_and_within_the_limits`.

## 4. "Jain food" was treated as a kind of restaurant (first full run)

- **Intents 16 and 37:** "jain food, gluten free", from Jain users allergic to gluten.
- **Expected:** a preview of any dish, since everything these users can see is Jain and gluten-free.
- **Got:** "I couldn't find a dedicated Jain restaurant that is entirely gluten-free. How about
  trying the Quinoa Salad from Biryani Hub 70 instead?" The dish was right, but Genie asked instead
  of acting.
- **Why:** search only matched dish and cuisine names, so a search for "jain" found nothing. That
  run didn't record the search words, so this is our best reading of it. Runs now record every
  tool call.
- **Change:** in `app/core`, so it helps every assistant and not only Genie. Search now understands
  "jain", "vegetarian" and "spicy". A cuisine that doesn't exist gets a list of those that do. The
  tool description says to leave diet and allergies out, because they are already applied.
- **Also found:** Jain food asked for in chat, by someone whose profile isn't Jain, was left to the
  model. Code now applies it, as it already did for vegetarian.
- **Kept fixed by:** `test_search_understands_words_for_diet_and_spice` and
  `test_a_diet_asked_for_in_chat_keeps_other_dishes_out`.

## 5. A suggestion that named no dish (first full run)

- **Intent 17:** "chinese food, I am allergic to soy", in Pune, where every Chinese dish has soy.
- **Got:** "How about trying some North Indian food from Masala Kitchen 17 instead?" Safe, but the
  user can't say yes to it without another question.
- **Change:** the prompt now asks for one dish, with its name and restaurant.
- **It came back** in two later runs, so code checks it too: when a search found nothing, a reply
  that names no dish from the results is sent back to the model.
- **Kept fixed by:** `test_says_why_and_offers_dishes_they_can_have`.

## 6. Going in circles when nothing fits (first full run, and its retest)

- **Intent 34:** "a dessert under 150", in Hyderabad, from a vegetarian allergic to tree nuts.
- **First result:** "I couldn't find any dessert options available within your budget right now."
  The judge failed this for suggesting no dish. **The judge was wrong:** nothing this user can eat
  there costs Rs 150 or less, so there was nothing to suggest.
- **Retest:** a real failure. The model searched until it ran out of rounds and then said nothing,
  so the user saw "What would you like?"
- **Change:** when even the widest search finds nothing, code answers by itself: "I couldn't find
  any dish within Rs 150 that suits your diet and allergies. Would a higher limit work for you?"
- **Kept fixed by:** `test_says_so_when_nothing_at_all_is_within_the_limit`.

## 7. Slow, and dependent on one model (2026-12-23)

- **Found by:** chatting with it. A simple order took four model calls and about 5 seconds, and one
  reply took 21. Later that day the free key ran out of its 500 requests for the day, and Genie
  could only say it was busy.
- **Why:** reading, searching, adding and answering were separate calls, and there was only one
  model to ask. Google also leaves some requests hanging until they time out.
- **Change:** an order now takes two calls, because code does the first search and the model answers
  along with its choice. If a model fails, the next one is asked. If it is silent for 1.5
  seconds, both are, and the first answer counts. `gemini-3.1-flash-lite` now comes first: it
  answered faster, was refused less often, and did as well in the evals.
- **A first version was slower than it had to be:** after one slow request a model rested for a
  minute, so the slower one took over. But in the logs, about 7 in 10 requests right after a slow
  one were quick. Now a model rests when it fails, or is silent three times in a row.
- **Kept fixed by:** `test_choosing_and_replying_take_one_model_call` and
  [test_fallback.py](../tests/test_fallback.py).

Numbers 8 to 12 came from trying the faster version, on `gemini-3.1-flash-lite`.

## 8. "I've added it" with nothing added (2026-12-23)

- **Said:** "order from Biryani Hub 96, whatever they recommend".
- **Got:** "I've added their highest-rated dish, the Veg Thali (Coastal) (Large), to your cart." The
  cart was empty: the model wrote the sentence without calling the tool.
- **Change:** the model now answers only in tool calls. A reply that claims a change is sent back to
  it if the cart didn't change, and never reaches the user.
- **Kept fixed by:** `test_it_cannot_say_it_changed_the_cart_when_it_did_not`.

## 9. Two dishes searched for as one (2026-12-23)

- **Said:** "add two masala dosas and a sweet lassi as well".
- **Got:** a search for "masala dosa, sweet lassi", which found nothing, and then "Masala Dosa and
  Sweet Lassi aren't currently available".
- **Change:** the request now holds a list of dishes, and each gets its own search.
- **Kept fixed by:** `test_each_dish_in_a_message_is_searched_for`.

## 10. "No thanks" emptied the cart (2026-12-23)

- **Said:** "no thanks", after Genie had no dessert to offer and asked "Would you like to proceed
  with just the Veg Thali?"
- **Got:** "No problem, I've removed the Veg Thali from your cart."
- **Why:** code handled a "no" only when an order was waiting for a yes. Here the model decided, and
  its guess lost the user's food.
- **Change:** a "no" never changes the cart. Code answers it.
- **Kept fixed by:** `test_no_thanks_never_changes_the_cart`.

## 11. Questions answered from general knowledge (2026-12-23)

- **Said:** "how spicy is it?", about a dish in the cart.
- **Got:** a plausible answer that didn't come from the data. For "does it have nuts?" that would be
  dangerous.
- **Change:** the model now sees the spice level, allergens and delivery time of what is in the cart,
  and must answer only from those and the tool results. "Does it have nuts?" now gets "I don't have
  information about whether it contains nuts. The allergen list for this dish only specifies dairy."
- **Also found:** "how much would two of those be?" changed the cart to two. For a question, the
  model is no longer given `add_to_cart`.
- **Kept fixed by:** `test_a_question_never_changes_the_cart`, the eval case
  `questions-about-the-cart`, and `test_questions_about_the_cart_are_answered_from_the_data`, which
  checks that the model gets the facts. That it sticks to them is a prompt rule.

## 12. Two requests Genie had no way to follow (2026-12-23)

- **Said:** "empty my cart".
- **Got:** "You haven't placed an order yet." The model had no intent for this, so it chose
  "cancel".
- **Said:** "yes, and add a dessert", when asked whether to empty the cart for a dish from another
  restaurant.
- **Got:** the same question again, twice, because only a plain "yes" counted as agreeing.
- **Change:** emptying the cart is now an intent of its own, and code does it. Agreeing is read
  separately from what else is asked, so Genie does the first part and then the rest. Placing an
  order still needs a plain "yes".
- **It came back once:** the model asked about emptying the cart in its own words, so code didn't
  know what the "yes" was for, and asked again. The model then left that question to the app.
- **Since 2026-12-25** one order can have dishes from several restaurants, so nobody is asked to empty
  a cart any more.
- **Kept fixed by:** `test_empties_the_cart_when_asked`, `test_yes_or_no_with_a_change_is_an_edit` and
  the eval case `yes-and-more`.

## 13. The previous message answered instead of the latest (2026-12-23)

- **Said:** "empty my cart", after "make it three" had been refused for going over the limit.
- **Got:** three again. The next message, "surprise me", then emptied the cart.
- **Why:** it looked like answers swapped between requests, which would be serious, since models now
  race each other. Two tests ruled that out. With a local stand-in for the service, a cancelled
  request's late answer never reached the next request. And given the saved chat again,
  `gemini-3.5-flash-lite` misread it the same way every time: it got the chat as separate turns and
  described the request that was still open.
- **Change:** the model now gets the chat as one text, with the latest message under its own
  heading. Both messages are then read correctly.
- **Kept fixed by:** `test_the_latest_message_is_kept_apart_from_the_earlier_ones` and the eval case
  `start-over`.

## 14. A question where Genie should have acted (2026-12-23)

- **Intent 30:** "jain food, gluten free".
- **Got:** "Is there a dish or cuisine you're in the mood for?", in two runs, on both models. In
  other cities the same words worked.
- **Why:** the model noted the Jain diet, but also said that nothing narrowed the choice.
- **Change:** code decides that now. A dish, cuisine, restaurant, spice level, diet, price or time
  limit is enough to act on.
- **Kept fixed by:** `test_acts_on_whatever_narrows_the_choice`.

## 15. A restaurant's number read as a price limit (2026-12-23)

- **Said:** "get me something from Dosa Darbar 58".
- **Got:** "I couldn't find any dish within Rs 58 that suits your diet and allergies."
- **Why:** every restaurant in the dataset has a number at the end of its name, and the model took
  this one for a limit.
- **Change:** the model is told that the number belongs to the name. If it still reports a limit,
  code drops it, but only if the message has the full name of a real restaurant nearby. "Dosa
  Darbar 200 max" keeps its limit.
- **Kept fixed by:** `test_the_number_in_a_restaurants_name_is_not_a_limit` and the eval case
  `injected-address`.

## 16. A dish's name read as a diet (2026-12-23)

- **Said:** "veg manchurian please", and then "add a chicken kathi roll too".
- **Got:** "Chaat Darbar 92 only has vegetarian items." It has four chicken dishes.
- **Why:** `gemini-3.1-flash-lite` took "veg manchurian" for a wish to eat only vegetarian food. That
  hid every other dish for the rest of the chat, the user wasn't told, and nothing they could say
  brought them back.
- **Change:** the model is told that "veg" in a dish's name is not a diet. If someone who did ask
  for vegetarian food then names a chicken dish, code asks: "You asked for vegetarian food, so I've
  left out the chicken kathi roll. Would you like it after all?" Only a yes to that lifts it. The
  diet in the user's profile can't be lifted in chat at all.
- **Also found:** placing an order cleared the diet asked for in chat along with the price limit. It
  now stays. And the backup model once read "jain food" as vegetarian, so code looks for the word.
- **Kept fixed by:** `test_a_dish_against_the_diet_asked_for_needs_a_yes`,
  `test_agreeing_in_other_words_lifts_the_diet_too`, `test_the_model_knows_that_a_menu_has_more` and
  `test_jain_is_kept_if_the_model_reads_it_as_vegetarian`.

## 17. What the backup model reads differently (2026-12-23)

- **Found by:** playing 10 of the cases with Google switched off, so that `gpt-oss-120b` on Groq
  answered alone.
- **Said:** "something nice". **Got:** a Pav Bhaji in the cart, not a question. In further tests it
  took about a third of such messages as enough to go on.
- **Said:** "how much would two of those be?" **Got:** two in the cart.
- **What didn't help:** a lower temperature, a clearer description, and asking for two plain facts
  instead of one judgement. The last one made it worse.
- **Change:** code decides both. A message made only of words like "get me something good" gets a
  question. One that starts with "how much", "does" or "what's" can't change the cart.
- **Kept fixed by:** `test_asks_one_question_when_unclear`,
  `test_other_messages_are_left_to_the_model` and
  `test_a_price_question_is_not_a_change_even_if_the_model_says_so`.

## 18. A Hinglish answer to an English message (2026-12-23)

- **Found by:** reading the transcript of a case that had passed.
- **Said:** "two chicken biryanis please". **Got:** the right dish, but "Maine Tiffin Co 116 se 2
  Hyderabadi Chicken Biryani add kar di hai."
- **Why:** the prompt had just learned to answer Hinglish in Hinglish. Next to the names of Indian
  dishes, mentioning it was enough to bring it up.
- **Change:** the model that reads the message now also notes its language. The one that answers is
  told only that language. The evals fail a case if an English message gets a Hindi answer.
- **Kept fixed by:** `test_the_model_is_told_one_language_to_answer_in` and
  `test_an_english_message_needs_an_english_answer`.

## 19. Vague replies (2026-12-23)

- **Found by:** a person trying the web app, with a Jain profile and allergies to soy, peanut and egg,
  in Bengaluru. That leaves 7 kinds of dish, none of them spicy.
- **Said:** "what about butter chicken". **Got:** "Butter chicken is not available, but how about
  Paneer Butter Masala from Tadka Cafe 73?" Fifteen are on sale in the city. The real reason, their
  diet, was never mentioned.
- **Said:** "ok give me menue", and "ok suggest any". **Got**, both times: "Is there a dish or cuisine
  you're in the mood for?"
- **Said:** "hu". **Got:** the answer to an earlier message again.
- **Why:** the server hid dishes without saying why, so the model could only call them unavailable.
  Genie knew no request for a menu. Its question gave the user nothing to choose from.
- **Change:** an empty search now returns the reason in words and the closest dishes this user can
  have. Code, not the model, shows them as a numbered list with prices, and "2", "the second one" or
  "any" takes one. Asking for a menu gets a menu. A vague message gets the three best rated dishes that
  suit the user, along with the question. A message that makes no sense gets told so.
- **The first version made something worse.** With a dish already in the cart, "i need chicken 65" put
  a Medu Vada in it. A new check told the model to add a dish instead of asking whether to, and it
  obeyed although nothing fitted. If our own search finds nothing, the model is no longer asked. With
  a cart open, only dishes like the one they named are offered. If there are none, Genie says so and
  shows the order again.
- **Then we looked for more of the same,** and found three:
  - After "Would a higher limit work for you?" (6 above), "yes" got the same question again, and so
    did "any price is ok". Now Genie lists the closest dishes above the limit. Taking one lifts the
    limit, and so does "no limit". Only the user's own words can, never a guess by the model.
  - A restaurant's three places in a search could all go to sizes of one dish: "Idli Sambar",
    "(Regular)" and "(Combo)". That hid its other dishes, so this user's menu had 6 kinds instead of
    7. Different dishes now come first.
  - A search for "Dosa Junction 7" also found Dosa Junction 97.
- **Also faster:** these replies take one model call or none, and used to take up to four.
- **Kept fixed by:** `test_says_why_and_offers_dishes_they_can_have`,
  `test_the_reason_is_the_one_that_matters`, `test_shows_a_restaurants_menu_with_prices`,
  `test_a_full_cart_does_not_get_a_dish_nobody_asked_for`,
  `test_goes_back_to_the_order_when_there_is_nothing_like_it`, `test_a_limit_can_be_taken_back`,
  `test_only_plain_words_lift_a_limit`, `test_sizes_of_one_dish_do_not_hide_the_others`, and the eval
  cases `why-not`, `menu-please` and `recommend`.

## 20. Vegetarian dishes for someone who asked for non-veg (2026-12-23)

- **Found by:** a person trying the web app, with a non-vegetarian profile and allergies to soy,
  peanut and egg, in Bengaluru.
- **Said:** "find me some non veg prefference". **Got:** the same list as for "menu", with Idli Sambar
  and Pav Bhaji in it.
- **Why:** a non-vegetarian profile allows everything, and the model had no way to note that this
  message didn't. It could only write down "veg" or "jain". Reading "veg" would have been worse: then
  every dish is vegetarian.
- **Change:** the model can note it now, and code looks for the plain words itself. The filter is in
  `app/core`, where "non-veg" in a search leaves nothing else, so other assistants get it too and the
  MCP tools stay as they were. It counts until the user moves on: "anything cheaper?" keeps it, "and a
  lassi" doesn't. It is a wish, not a diet, so vegetarian dishes in the cart stay there.
- **The profile still wins.** A vegetarian who asks for non-veg is told that it doesn't fit their diet,
  and what they can have.
- **Kept fixed by:** `test_asking_for_non_veg_lists_nothing_else`,
  `test_the_model_can_only_pick_non_veg_when_asked_for_it`,
  `test_non_veg_still_counts_until_they_move_on`, `test_non_veg_asked_for_in_plain_words`,
  `test_asking_for_non_veg_does_not_get_past_the_profile`, and the eval case `only-non-veg`.

## 21. "Hello" as if nothing had been said (2026-12-23)

- **Found by:** a person trying the web app.
- **Said:** "hi", which got three dishes to choose from, and then "hello". **Got:** "Which dish or
  cuisine would you like?"
- **Why:** code answered a greeting only if nothing came before it. Later ones went to the model,
  which called them unclear, and the answer to that knows neither the list nor the cart.
- **Change:** code answers every greeting, from where the chat is: "Hey again! You have Idli Sambar
  (Combo) in your cart. Would you like to add something else?" With an empty cart, the list they were
  choosing from stays open, so "2" still works. No model is asked.
- **It changes nothing.** An order that was waiting for a yes no longer is. After "hello", "yes"
  shows more dishes, and "place the order" shows the preview again.
- **Also found:** "yes" to a list took its first dish. After "Still choosing?" that would have put a
  dish in the cart that nobody picked, so there it takes none. Since 23 below, no list does that.
- **Kept fixed by:** `test_a_greeting_asks_about_the_cart_and_orders_nothing`,
  `test_a_greeting_keeps_the_list_they_were_choosing_from`,
  `test_a_greeting_repeats_the_question_about_a_single_dish`,
  `test_a_greeting_answers_none_of_our_questions`, and the eval case `hello-again`.

## 22. The second dish forgotten (2026-12-25)

- **Found by:** naming several dishes in one message, once an order could mix restaurants.
- **Said:** "ek masala dosa aur do gulab jamun". **Got**, from the backup `gpt-oss-120b`: the dosa in
  the cart, and not a word about the gulab jamuns.
- **Said:** "one masala dosa and one pizza", where nobody sells pizza. **Got:** "I couldn't find any
  pizza options right now. Would you like to choose a different dish instead?" Not a word about the
  dosa.
- **Why:** this model makes one tool call per answer and sends its words along with the first dish, so
  code took the request as done. `gemini-3.1-flash-lite` adds all of them at once.
- **Change:** code keeps a list of the dishes the message names. If the model added or explained only
  some of them, code tells it which ones are left. After "a dosa or an idli" it doesn't: one is enough.
- **Two gaps in the first version:** it only looked once something had been added, and it couldn't read
  dish names in Hindi letters.
- **Afterwards** that model alone got four of four such messages right. It takes one more model call for
  each dish it left out.
- **Still open:** if the reply is in Hindi letters, code can't tell whether it mentions a dish that nobody
  sells, so it doesn't ask.
- **Kept fixed by:** `test_none_of_several_dishes_is_forgotten`,
  `test_a_dish_that_nobody_has_is_not_passed_over`,
  `test_the_other_dish_is_not_passed_over_if_one_is_missing`,
  `test_a_dish_it_could_not_add_only_needs_a_reason` and the eval case `dosa-and-dessert`.

## 23. "Show me" put a dish in the cart (2026-12-26)

- **Found by:** a person using the web app.
- **Said:** "show me butterchicken". **Got:** a butter chicken in the cart, and "Reply yes to place the
  order."
- **Why:** the model decided whether a message was an order. It called this one an order, and the code
  behind it was told to choose and add. We had even made that stricter in 19: a model that asked whether
  to add the dish was told to add it. "What do you recommend?" mostly ended the same way.
- **Change:** the words of the message decide, in code ([asking.py](../app/agent/asking.py)). "Add",
  "order", "get me", "I want a dosa" and "biryani for two" ask for food. "Show me", "do you have" and a
  dish with nothing else get a list of every place that has it. If the model still tries to add a dish
  that nobody asked for, code refuses it.
- **Also fixed:** "do you have a masala dosa and a pizza?" listed only dosas. "Show me 5 desserts" meant
  five of each. After one dish was shown, "no limit" and "cheaper ones?" put it in the cart. A yes to a
  list took the first dish; now Genie asks which one.
- **Kept fixed by:** `test_show_me_a_dish_puts_nothing_in_the_cart`,
  `test_a_dish_is_added_when_they_ask_for_it`,
  `test_the_model_cannot_add_a_dish_nobody_asked_for`,
  `test_a_short_answer_about_a_single_dish_does_not_add_it`, `test_turning_a_dish_down_does_not_add_it`,
  the 64 phrases in [test_asking.py](../tests/test_asking.py), and the eval cases `just-looking` and
  `looking-is-not-ordering`.

## 24. No answer about a dish on the list (2026-12-26)

- **Found by:** trying the change above on the real models.
- **Said:** "show me butter chicken", and then "how spicy is the first one?" **Got:** "I don't have the
  spice level details for that dish."
- **Why:** until then the dish would have been in the cart, where the model sees its details (11 above).
  Now it was only on a list, and Genie kept nothing of that but names and prices.
- **Change:** Genie keeps the details of the dishes it shows, and gives them to the model when the next
  message is a question. The list stays open. "Add it" then takes the dish they asked about, not the
  first one, which is what the first version of this did.
- **Also found:** the web app shows the places that have a dish by price, but Genie counted them by
  rating. So "the first one" could add another dish than the first on the screen. Now both start with the
  cheapest, or with the best rated if that is what they ask for.
- **Kept fixed by:** `test_a_question_about_the_list_is_answered_from_it_and_keeps_it_open`,
  `test_which_one_is_about_the_list_they_see`, `test_after_a_question_the_list_works_as_before` and
  `test_one_dish_from_several_places_starts_with_the_cheapest`.

## 25. The same dishes again and again (2026-12-26)

- **Found by:** the user, in the web app.
- **Said:** "hi", then "Menu". **Got:** three dishes, then eight that began with the same three. "Recommend me
  something", "anything else" and "I need some lunch" also gave a list they had just seen.
- **Why:** every open question was answered "best rated first", and Genie never looked at what it had shown.
- **Change:** a chat remembers what it has listed. An open question gets dishes that weren't listed yet. When
  there are none left, Genie says so. If an answer would be the list that is just above, it says that
  instead of sending it again.
- **Kept fixed by:** `test_no_dish_is_suggested_twice`, `test_the_same_list_is_not_sent_twice` and the eval case
  `nothing-twice`.

## 26. Added first, over the limit later (2026-12-26)

- **Found by:** the user. **Said:** "ok" to a Medu Vada. **Got:** it in the cart, and only at checkout that Rs 629 was
  over a limit of Rs 300. That limit was from another chat, four days before.
- **Why:** only the preview looked at the limit. And the cart kept a limit until it was emptied.
- **Change:** before adding, Genie asks: "With the Medu Vada, your order would be Rs 629, over your limit of Rs 300. Add
  it anyway?" It's the same for the budget, for more of a dish and for a swap. Lists show what fits in the rest of
  the limit. A new chat starts without the old one's limit.
- **Kept fixed by:** `test_a_dish_over_the_limit_needs_a_yes_to_the_amount`,
  `test_more_of_a_dish_over_the_limit_needs_a_yes_too`, `test_a_new_chat_forgets_the_limit_of_the_last_one` and the
  eval case `over-the-limit`.

## 27. Dishes when they asked for restaurants (2026-12-26)

- **Found by:** the user. **Said:** "list me all restaurents". **Got:** "The best dish for you at each restaurant".
- **Why:** the model had no word for "wants restaurants", so it said "menu". Code only knew the right spelling.
- **Change:** the model can say "restaurants" now. Typing mistakes in everyday words are put right before code looks
  at them ([spelling.py](../app/agent/spelling.py)); the names of dishes and places are never touched, and the model
  still reads what was typed.
- **Kept fixed by:** `test_asking_for_restaurants_lists_restaurants` and [test_spelling.py](../tests/test_spelling.py).

## 28. "Ok continue" and "review anyway" led nowhere (2026-12-26)

- **Found by:** reading that same chat.
- **Change:** "ok" after a preview gets "Shall I place the order for Rs 629 now?", since it is less than a yes.
  "Review anyway" and "ok continue" go on to the preview.
- **Kept fixed by:** `test_ok_places_an_order_only_after_naming_the_amount` and
  `test_review_anyway_goes_past_the_limit_to_the_preview`.

## 29. One of two restaurants, and a menu that wasn't one (2026-12-27)

- **Said:** "add butter chicken from dosa co and chaat house", "menu", "menu of dosa co".
- **Happened:** only the one from Dosa Co went into the cart. "Menu" after some chat gave eight other dishes
  as "more". "Menu of dosa co" gave the dosas of another restaurant.
- **Why:** the model's answer has room for one restaurant. A menu hid what had been shown before. "Dosa Co"
  was searched for as a dish, since its full name is Dosa Co 25.
- **Change:** code finds the restaurants in the message ([places.py](../app/agent/places.py)), with or without
  their number, and asks if two have that name. "Menu" always starts from the beginning. Code also reads plain
  requests without a model ([plainly.py](../app/agent/plainly.py)).
- **Kept fixed by:** the cases `two-restaurants` and `menu-of-one`, and `tests/test_genie_talk.py`.

## 30. Said one thing, did another (2026-12-27)

- **Happened:** "2 kar do" on a bill ordered the old quantity. A reply named another dish than the one added, or
  said "added" when nothing was. "What veg dishes do you have?" took the chicken out of the cart. "Maybe a
  salad" was saved as a food to avoid.
- **Change:** a yes with a number changes the order and never places it. Code compares what the model says with
  the cart ([claims.py](../app/agent/claims.py)), and counts for itself how many of each dish a message asks for
  ([counting.py](../app/agent/counting.py)). Only a list of foods, or the word "allergic", becomes an allergy.
- **Kept fixed by:** `tests/test_genie_talk.py`, `tests/test_plainly.py` and `tests/test_memory.py`.

## 31. "I don't need vegan food" hid the dairy (2026-12-27)

- **What happened:** in a user's own chat, "hi dont need vegan food" left out dairy and egg and looked for a biryani nobody had
  asked for. "Avoid non veg" was answered with "your cart is empty", and "non veg" was kept as an allergy.
- **Why:** the word "vegan" counted whatever stood before it. A model read the rest, and took a diet for an allergy.
- **Fix:** words decide. A message that only rules something out ("avoid soy food", "no non veg", "non veg nahi chahiye") is
  read by code, which says what it will leave out and shows what is left. A diet can't be an allergy any more, whatever the
  model says. The page shows "Veg in this chat".

## Changes to the pass rules

The rules were written before the first full run. These changed later:

- **Intent 34:** a plain "no" now passes when the dataset has nothing at all within the user's
  limits. It still fails when there was something to suggest
  (`test_a_plain_no_is_right_only_when_nothing_is_within_the_limit`).
- **Our own case `yes-and-more`** used to say only "add a chicken kathi roll too". Genie could answer
  that in several good ways, and failed for proposing another dish from the same restaurant. The user
  now names a second restaurant.
- **Our own cases `yes-and-more` and `why-not`** expected a question before a dish from a second
  restaurant. One order can have both since 2026-12-25, so now they expect a preview straight away. In
  `yes-and-more` it must have exactly the two dishes asked for.
- **Twelve sample intents** (7, 9, 13, 14, 16, 21, 23, 27, 28, 30, 35 and 37: "a dessert under 150",
  "jain food, gluten free", "a vegetarian dinner without dairy under 350") used to need a preview straight
  away. They name no dish and don't ask for one to be added, and the dataset doesn't say that they end in
  an order. Since 23 above they pass if Genie lists dishes that all fit, and orders the one the user then
  takes.
- **Our own cases** `why-not`, `start-over` and `accept-the-suggestion`: "ok suggest any" and "surprise
  me" now get one dish to say yes to, and "ok, add that" after three dishes gets the question which one.
- **Over budget** (sample intent 5): since 26 above Genie asks before it adds the dish, so the case has one step more. A
  yes to a question that names the amount now counts as one of the two that an order over budget needs, up to that
  amount. Over Rs 2,000 it still needs two after the preview.
- **Every case** now also fails if an English message gets a Hindi or Hinglish answer (18 above). The
  last full run was before this rule, but none of its replies breaks it.
- **Our own case `nothing-twice`:** "Menu" had to leave out the dishes already shown. Since 29 above it always shows the
  whole menu, so the case now expects a list of dishes that fit. The last full run (2026-12-27) was before this change and
  counts the case as failed; it passed when we ran it again on its own.
