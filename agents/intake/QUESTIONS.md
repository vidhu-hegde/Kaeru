# Intake agent — questions

**Owner:** Sahana Jay · **Workstream:** Planning and memory · **Due:** Fri Nov 13
**Status:** Waiting for team input on the [Open questions](#open-questions)

Intake builds the user's profile, fitness info, emergency contacts and, if they have no
booking yet, a campsite **Watch**. It asks **one question at a time**, in plain words, and
offers choices wherever it can.

The questions are checked against:

- the project proposal (Nov 6): trips of 1 to 4 nights, one hiker per trip; the profile has
  fitness level, recent hike stats, experience and up to 2 emergency contacts; campsite
  alerts go by text and email
- the shared data formats on `feat/contracts` (schema 1.0.0)
- Hussain's campground data on `hussain/ridb-data`

Changes are listed under [What changed](#what-changed).

## How to read this doc

Each question lists:

- **Choices:** what the user sees. *(free text)* means a typed answer.
- **Saves to:** where the answer goes. `Watch.*` and `Reservation.*` are shared formats.
  `profile.*` and `contacts.*` belong to Intake and user memory (not shared formats yet).
- **Ask when:** shown only when this holds. If nothing is listed, it is always asked.
- **Check:** done by code, never by the LLM. If a check fails, explain why in plain words
  and ask the same question again.

## Order and length

**21 questions at most.** Most users see fewer: people with a booking skip Q4–Q11, and
Q7, Q15 and Q20 show only when they apply.

The trip comes first because the campsite alert is what users come for:

| Section | Questions | Needed before |
|---|---|---|
| 1. Your trip | Q1–Q11 | The Watch starts as soon as this section is saved |
| 2. Your hiking | Q12–Q15 | Hike planning |
| 3. Emergency contacts | Q16–Q20 | Hike planning and check-ins |
| 4. Review and save | Q21 | Saving anything |

Answers are saved as they are given. A user who stops after section 1 still gets campsite
alerts, and next time Intake picks up at the next unanswered question. Planning cannot start
until sections 2 and 3 are done.

---

## 1. Your trip

**Q1. What should we call you?**
- Choices: *(free text)*
- Saves to: `profile.display_name`

**Q2. Which park are you visiting?**
- Choices: Yosemite National Park · Acadia National Park
- Saves to: `trip.park` (the park also sets the time zone; we never ask for it)

**Q3. Do you already have a campsite booked?**
- Choices:
  - Yes, I have a booking.
  - No, I want TrailMate to watch for an opening.
- If Yes: go to the **Confirmation Reader** (paste the booking email). It fills
  `Reservation`, and the user confirms each field. Then skip to Q12.
- If No: continue with Q4 to build a `Watch`.

**Q4. Which campground would you like? You can pick more than one.**
- Ask when: Q3 = No
- Choices (multi-select):
  - Yosemite: Upper Pines · North Pines · Either one is fine
  - Acadia: Blackwoods · Seawall · Either one is fine
- Saves to: `Watch.campground_ids`
  (Upper Pines 232447 · North Pines 232449 · Blackwoods 232508 · Seawall 234674)
- Tip to show: "Picking both gives you a better chance of getting a site."

**Q5. What day would you like to arrive?**
- Ask when: Q3 = No
- Choices: *(date picker)*
- Saves to: `Watch.start_date` (the first night)
- Check: the date is in the future and the campground is open that day
  (`closed_from` / `closed_to` in `data/clean/campgrounds.csv`).

**Q6. What day would you like to leave?**
- Ask when: Q3 = No
- Choices: *(date picker, limited to 1–4 days after the arrival date)*
- Saves to: `Watch.end_date` (departure day, so nights = leave − arrive)
- Check: **1 to 4 nights** (v1 supports trips of 1 to 4 nights), and within the park's stay
  limit (see [Stay limits](#stay-limits)). If the user wants longer, say "TrailMate plans
  trips of up to 4 nights for now."

**Q7. If we can't find a site for the whole trip, what's the fewest nights you'd take?**
- Ask when: Q3 = No, and the trip is longer than 1 night (otherwise save 1 without asking)
- Choices: 1 night · 2 nights · 3 nights · All of them *(only up to the trip length)*
- Saves to: `Watch.min_nights`
- Check: no more than the number of nights from Q5–Q6 (the Watch format rejects anything
  higher).

**Q8. How many people are staying at the campsite, including you?**
- Ask when: Q3 = No
- Choices: 1 · 2 · 3 · 4 · 5 · 6
- Saves to: `Watch.filters.min_people`
- Check: no more than the largest `max_people` in `campsites.csv` for the chosen
  campgrounds (6 for every regular site as of Nov 10). If the group is bigger, say "Most
  sites hold 6 people. Larger groups need a group site or more than one site."
- Note: this is only so the site fits everyone. Hikes are planned for one hiker, the user
  (see the [Known limits](#known-limits)).

**Q9. What will you be sleeping in?**
- Ask when: Q3 = No
- Choices: A tent · An RV, van or trailer · Either is fine
- On the same screen, a checkbox: **"I need a wheelchair-accessible site."**
- Saves to: `Watch.filters.site_types` (see [Site type mapping](#site-type-mapping)) and
  `Watch.filters.accessible` (checked → `true`; unchecked → `null`, which means any site)

**Q10. What's your mobile number? We'll text you the moment a campsite opens up.**
- Ask when: Q3 = No
- Choices: *(phone number)*
- Saves to: `contacts.self.phone` (the Watch keeps only the ID, `Watch.contact_ref`)
- Check: valid US mobile number, stored as `+12075551234`.

**Q11. What's your email address? We'll send the same alert there too, in case a text doesn't come through.**
- Ask when: Q3 = No
- Choices: *(email)*
- Saves to: `contacts.self.email`
- Check: valid email address.
- Why both: campsites go fast, so we alert on both channels. The Twilio trial only texts
  numbers we've approved, so email is the backup.
- **Not asked; set by default and shown on the review screen (Q21):**
  - **Night alerts:** no campsite texts between 10 pm and 7 am in the park's time zone
    (`Watch.quiet_hours`). Emails still arrive. The user can turn this off on the review
    screen. Show with it: "This is only for campsite alerts. If you miss a hike check-in, we
    alert your emergency contacts right away, at any hour."
  - **Trip name:** built by code from the answers, e.g. "Upper Pines, Jun 10–13"
    (`Watch.nickname`). The user can edit it on the review screen. It must not contain
    names, phone numbers or health details: it is the only Watch detail the Notifier's LLM
    sees.

## 2. Your hiking

The proposal's profile has three parts: **experience** (Q12), **fitness level** (Q13) and
**recent hike stats** (Q14–Q15). Code turns them into the numbers the Planner and Safety
Guard use (see [Fitness mapping](#fitness-mapping)).

**Q12. How often do you go hiking?**
- Choices: Rarely or never · A few times a year · Once or twice a month · Every week or more
- Saves to: `profile.experience`
- Used by: the fitness mapping ("Rarely or never" lowers the limits one step) and the Safety
  Guard's difficulty-vs-fitness check.

**Q13. How would you describe your fitness right now?**
- Choices:
  - I prefer short, easy walks.
  - I can walk a few miles comfortably.
  - I can handle longer walks and some hills.
  - I'm comfortable on long, hard hikes.
- Saves to: `profile.fitness_level` (`beginner` · `moderate` · `good` · `very_good`)

**Q14. What's the longest hike you've done in the last 6 months?**
- Choices: Under 2 miles · 2–5 miles · 5–8 miles · 8–12 miles · More than 12 miles ·
  I haven't hiked in the last 6 months
- Saves to: `profile.recent_longest_miles` (top of the range; `null` if none)

**Q15. About how much uphill did that hike have?**
- Ask when: Q14 is not "I haven't hiked in the last 6 months"
- Choices:
  - Mostly flat
  - Some small hills
  - A long climb (about 1,000–2,000 ft)
  - A big climb (more than 2,000 ft)
  - I'm not sure
- Saves to: `profile.recent_climb_ft` (`null` if "I'm not sure")

## 3. Emergency contacts

Show first: "If you don't check in after a hike, we'll text the people you add here, along
with your hike plan. They don't need an account. We never call rescue services. That's up
to your contact or you."

**Q16. Who should we contact if you don't check in after a hike? What's their name?**
- Choices: *(free text)*
- Saves to: `contacts[0].name`
- Ask when: always. At least one contact is needed (see open question O1).

**Q17. How do you know them?**
- Choices: Parent · Spouse or partner · Brother or sister · Other family · Friend · Other
- Saves to: `contacts[n].relationship`

**Q18. What's their mobile number?**
- Choices: *(phone number)*
- Saves to: `contacts[n].phone`
- Check: valid **US** mobile number, stored as `+12075551234`. Non-US numbers are not
  supported in v1 (see the [Known limits](#known-limits)).

**Q19. Have you told them they're your emergency contact?**
- Choices: Yes, they know · Not yet, I'll tell them before the trip
- Saves to: `contacts[n].informed`
- If "Not yet": remind the user before the trip starts. A text from an unknown number
  could be ignored.

**Q20. Would you like to add a second emergency contact?**
- Ask when: only one contact has been added.
- Choices: Yes · No
- If Yes: ask Q16–Q19 again for `contacts[1]`. Two contacts at most.

## 4. Review and save

**Q21. Here's everything you told us. Does it look right?**
- Always shown. The user confirms before anything is final.
- Shows every answer, plus the defaults from Q11 (night alerts, trip name).
- Each line has its own **Change** button. Changing one answer re-asks that question and
  any follow-ups that depend on it (e.g. a new park re-asks the campground, new dates
  re-ask the fewest nights). No other answers are lost.
- Choices: Looks good, save it · Change something

---

## Rules for the Intake agent

1. One question per message. Plain words, no jargon (no "loop", "site type", "ID").
2. Use choices wherever possible. Free text is only for names, phone numbers and emails.
3. Show a follow-up only when it applies (the Q3 branch, Q4 depends on Q2, Q7, Q15, Q20).
4. Changing one answer never loses the others. Answers are saved as they are given, so a
   restart resumes at the next unanswered question.
5. Code checks every answer (dates, trip length, phone numbers, stay limits, people). The
   LLM only words the question and explains why an answer didn't pass.
6. Intake never books, pays or contacts anyone. It only saves the profile and the Watch.
7. Only ask for what something uses. Fitness and contact details never go into the Watch or
   into any prompt that doesn't need them (CLAUDE.md, "Context management").

## Fitness mapping

> **⚠ Placeholder numbers, not confirmed.** These were picked to get started, with no source
> behind them. The Planner and Safety Guard rely on them, so **Supriya must sign off or
> replace them with sourced values** before they are used in planning or safety checks (O2).

Code works out two limits per user: `max_daily_miles` and `max_daily_climb_ft`.

**Step 1: start from fitness level (Q13).**

| Q13 answer | Miles | Climb (ft) |
|---|---|---|
| Short, easy walks (`beginner`) | 3 | 500 |
| A few miles (`moderate`) | 6 | 1,200 |
| Longer walks, some hills (`good`) | 10 | 2,500 |
| Long, hard hikes (`very_good`) | 14 | 4,000 |

**Step 2: adjust for experience (Q12).** "Rarely or never" moves the starting row down one
row in the Step 1 table (beginners stay at the beginner row). Other answers keep the row.

**Step 3: adjust with recent hike stats (Q14–Q15).** Recent hikes are real evidence, so they
can move the limit either way:

- Miles: use the **average** of the row's miles and the top of the Q14 range.
- Climb: Q15 maps to Mostly flat 300 · Small hills 800 · Long climb 2,000 · Big climb 3,000.
  Use the **average** with the row's climb.
- "I haven't hiked in the last 6 months" or "I'm not sure": keep the row's value.
- Example: "A few miles" (6 mi, 1,200 ft) + longest recent hike 8–12 miles with a long climb
  → (6 + 12) / 2 = **9 miles**, (1,200 + 2,000) / 2 = **1,600 ft**.

**Step 4: show it.** The review screen says, in plain words, "We'll plan hikes up to about 9
miles with up to 1,600 ft of climbing." The user can't type a higher number. They change
their answers instead, which keeps the limits coming from code.

## Site type mapping

Site types found in `data/clean/campsites.csv`. We never watch `MANAGEMENT` sites (staff use)
or group sites.

| Q9 answer | `Watch.filters.site_types` |
|---|---|
| A tent | `STANDARD NONELECTRIC`, `TENT ONLY NONELECTRIC`, `WALK TO` |
| An RV, van or trailer | `STANDARD NONELECTRIC`, `RV NONELECTRIC` |
| Either is fine | `STANDARD NONELECTRIC`, `TENT ONLY NONELECTRIC`, `WALK TO`, `RV NONELECTRIC` |

Notes: North Pines has no tent-only sites, and `WALK TO` sites are only at Seawall. Whether
an RV fits `STANDARD NONELECTRIC` depends on `allowed_equipment` (O5).

## Stay limits

RIDB has no stay limits. Hussain copied them by hand from the park websites into
`data/clean/campgrounds.csv` (`stay_limit_*` columns). Intake must read them from there and
never hard-code them. As of Nov 10:

| Park | Peak season | Peak limit | Year limit |
|---|---|---|---|
| Yosemite (Upper / North Pines) | May 1 – Sep 15 | 7 nights | 30 nights |
| Acadia (Blackwoods / Seawall) | Fri of Memorial Day weekend – Columbus Day | 14 nights | 30 nights |

- **v1 trips are 1 to 4 nights**, which is under every peak limit. The stay-limit check
  still matters for the yearly limit and for trips the same user has already saved.
- **The limits are park-wide, not per campground.** In Yosemite, 7 nights is the most across
  all Valley and Wawona campgrounds together (`stay_limit_peak_scope`). In Acadia, 14 nights
  is across all Acadia campgrounds. A Watch on two campgrounds still gets one limit.
- **Peak season is stored as text** (e.g. "Friday of Memorial Day weekend – Columbus Day"),
  so code can't compare a date against it yet. Requested as real dates on Hussain's data
  pull request (#2). Until then, the stay-limit check works out the dates itself.

## Known limits

- **One hiker per trip.** v1 plans hikes for the user only (group trips are planned for v3).
  Q8 asks how many people are staying only so the campsite fits everyone.
- **Trips of 1 to 4 nights**, day hikes only (no overnight backpacking).
- **US phone numbers only.** Emergency contacts and text alerts need a US mobile number.
  Many Yosemite visitors come from abroad, so international numbers are a likely later
  improvement. Out of scope for the class demo.
- **Not yet tried by real users.** Before Fri Nov 13, two people who aren't on the team
  should click through the questions. Note where they hesitate or misread a question, and
  log the fixes in `docs/IMPROVEMENTS.md`.

---

## What changed

### Checked against the proposal (this version)

| Change | Why |
|---|---|
| Leave date limited to 1–4 nights after arrival (Q6), fewest-nights choices up to 3 (Q7) | The proposal's scope is trips of 1 to 4 nights. |
| Brought back "How often do you go hiking?" (Q12) and fitness level as its own question (Q13) | The proposal's profile includes experience and fitness level. Both now feed the fitness mapping and the Safety Guard, so they're used. |
| Added recent hike stats: longest hike in the last 6 months and its climb (Q14–Q15) | The proposal's profile includes recent hike stats. They're real evidence, not just a self-rating. |
| Replaced "How far can you comfortably hike?" and "How do you feel about uphill?" | Recent hike stats cover the same ground with real numbers. |
| Ask for both mobile number and email (Q10–Q11) instead of one or the other | The proposal sends campsite alerts by text and email, with email as backup for Twilio trial limits. |
| Q8 now says "staying at the campsite"; "one hiker per trip" added to Known limits | v1 plans hikes for one hiker. Group size is only for fitting the campsite. |
| Closed O7 (hiking alone or with others) as out of scope | v1 is one hiker per trip. Group trips are planned for v3. |
| Emergency contacts are told they'll get the hike plan and don't need an account | Matches the proposal's description of contacts. |
| Fitness mapping rewritten in four steps | It now combines fitness level, recent hike stats and experience. Still placeholders. |

The result: 21 questions at most (up from 18).

### Draft 3

| Change | Why |
|---|---|
| Trip questions moved first, emergency contacts after hiking | The campsite alert is why people come. Contacts are only needed before planning. |
| Night alerts and trip name are defaults on the review screen, not questions | Most people accept the default, so they don't need their own screen. |
| Accessible site is a checkbox on the tent/RV screen | One fewer screen. |
| "Fewest nights" is skipped for 1-night trips | The only possible answer is 1. |
| Party-size check reads the cap from the data | No hard-coded 6. |
| Fitness numbers marked as unconfirmed placeholders | No source yet, and Safety depends on them. |
| Added Known limits (US-only numbers, user test still to do) | Be clear about what v1 doesn't cover. |

### Draft 2 (from Draft 1)

| Change | Why |
|---|---|
| Added "Do you already have a campsite booked?" | Users with a booking go to the Confirmation Reader, which fills `Reservation`. |
| Campground question allows both campgrounds | `Watch.campground_ids` is a list, and more campgrounds means a better chance of an opening. |
| **Removed** "specific campsite number" | The Watch format has no campsite filter (O3). |
| Added fewest nights, people, tent/RV, accessible, how to reach the user, night alerts, trip name | All are fields in the Watch format. Draft 1 never asked how to reach the user. |
| First emergency contact required, plus "Have you told them?" | The check-in alert doesn't work without a contact, and the contact should expect our text. |
| Review is always shown | Project rules have the user confirm before saving. |
| Code checks for dates, season, stay limit and people | Numbers and rules come from code and data, not the LLM. |

## Draft 1's team questions: what we found

- **Francesca (Watch / Reservation fields):** answered by `schemas/watch.py` and
  `schemas/reservation.py` on `feat/contracts`. The Watch requires `nickname`,
  `campground_ids`, `start_date`, `end_date`, `min_nights` and `contact_ref`. Filters and
  quiet hours are optional. Reservation is filled by the Confirmation Reader.
- **Hussain (campsite numbers, stay limits):** every campsite has a `site_name`, but the
  Watch format has no field for it (O3). Stay limits are in `campgrounds.csv` (table above).
- **Supriya (fitness info for Safety):** still open (O2, O8).

## Open questions

- **O1 (team, Supriya):** Should one emergency contact be *required*? The proposal says "up
  to 2", which allows zero. This draft requires one. If not required, what does the
  check-in step do for a user with no contacts?
- **O2 (Supriya, Planner):** Is this profile (experience, fitness level, recent hike stats)
  enough for the Safety Guard's difficulty-vs-fitness check? Please confirm or replace the
  placeholder numbers and steps in the [Fitness mapping](#fitness-mapping), ideally with a
  source.
- **O3 (Francesca, Hussain):** Do we want a specific-campsite option? It would need a new
  `Watch.filters.site_names` field (schema change: version bump plus contracts owner
  approval). *Suggestion: drop it for v1.*
- **O4 (answered):** Party size is capped at 6. Every non-group, non-staff site in all four
  campgrounds has `max_people` = 6 in `campsites.csv` (Nov 10 data).
- **O5 (Hussain):** For "RV, van or trailer", do we filter on `site_type` alone or also on
  `allowed_equipment` and `max_vehicle_length_ft`? If we use length, we also need to ask for
  the RV's length.
- **O6 (Francesca / user memory):** `profile` and `contacts` aren't shared formats yet. Do
  they stay inside Intake and memory, or become a `UserProfile` format? Safety and the
  Check-in timer will need to read them.
- **O7 (closed, out of scope):** "Will you hike alone or with others?" v1 is one hiker per
  trip, so it's not asked. Revisit with group trips in v3.
- **O8 (Supriya):** Altitude. Yosemite Valley is about 4,000 ft and many trails climb much
  higher, so a beginner may struggle more than the miles suggest. Is that a Safety rule on
  the trail data, or does Intake need to ask something (e.g. "Have you hiked at high
  altitude before?")?
