# Intake agent — questions

**Owner:** Sahana Jay · **Workstream:** Planning and memory · **Due:** Fri Nov 13
**Status:** Waiting for team input on the [Open questions](#open-questions)

Intake builds the user's profile, fitness info, emergency contacts and, if they have no
booking yet, a campsite **Watch**. It asks **one question at a time**, in plain words, and
offers choices wherever it can.

The questions are checked against the shared data formats on `feat/contracts` (schema 1.0.0)
and Hussain's campground data on `hussain/ridb-data`. Changes are listed under
[What changed](#what-changed).

## How to read this doc

Each question lists:

- **Choices:** what the user sees. *(free text)* means a typed answer.
- **Saves to:** where the answer goes. `Watch.*` and `Reservation.*` are shared formats.
  `profile.*` and `contacts.*` belong to Intake and user memory (not shared formats yet).
- **Ask when:** shown only when this holds. If nothing is listed, it is always asked.
- **Check:** done by code, never by the LLM. If a check fails, explain why in plain words
  and ask the same question again.

## Order and length

**18 questions at most** (plus one fallback). Most users see fewer: people with a booking skip
Q4–Q10, and the fallback and second-contact questions show only when needed.

The trip comes first because the campsite alert is what users come for:

| Section | Questions | Needed before |
|---|---|---|
| 1. Your trip | Q1–Q10 | The Watch starts as soon as this section is saved |
| 2. Your hiking | Q11–Q12 | Hike planning |
| 3. Emergency contacts | Q13–Q17 | Hike planning and check-ins |
| 4. Review and save | Q18 | Saving anything |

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
  `Reservation`, and the user confirms each field. Then skip to Q11.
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
- Choices: *(date picker)*
- Saves to: `Watch.end_date` (departure day, so nights = leave − arrive)
- Check: after the arrival date, and within the stay limit (see [Stay limits](#stay-limits)).

**Q7. If we can't find a site for the whole trip, what's the fewest nights you'd take?**
- Ask when: Q3 = No, and the trip is longer than 1 night (otherwise save 1 without asking)
- Choices: 1 night · 2 nights · 3 nights · … · All of them *(only up to the trip length)*
- Saves to: `Watch.min_nights`
- Check: no more than the number of nights from Q5–Q6 (the Watch format rejects anything
  higher).

**Q8. How many people are coming, including you?**
- Ask when: Q3 = No
- Choices: 1 · 2 · 3 · 4 · 5 · 6
- Saves to: `Watch.filters.min_people`
- Check: no more than the largest `max_people` in `campsites.csv` for the chosen
  campgrounds (6 for every regular site as of Nov 10). If the user's group is bigger, say
  "Most sites hold 6 people. Larger groups need a group site or more than one site."

**Q9. What will you be sleeping in?**
- Ask when: Q3 = No
- Choices: A tent · An RV, van or trailer · Either is fine
- On the same screen, a checkbox: **"I need a wheelchair-accessible site."**
- Saves to: `Watch.filters.site_types` (see [Site type mapping](#site-type-mapping)) and
  `Watch.filters.accessible` (checked → `true`; unchecked → `null`, which means any site)

**Q10. How should we tell you when a campsite opens up?**
- Ask when: Q3 = No
- Choices: Text message · Email. Then ask for the number or email address.
- Saves to: `contacts.self` (the Watch keeps only the ID, `Watch.contact_ref`)
- Check: valid US mobile number (stored as `+12075551234`) or a valid email address.
- **Not asked; set by default and shown on the review screen (Q18):**
  - **Night alerts:** no campsite texts between 10 pm and 7 am in the park's time zone
    (`Watch.quiet_hours`). The user can turn this off on the review screen. Show with it:
    "This is only for campsite alerts. If you miss a hike check-in, we alert your emergency
    contacts right away, at any hour."
  - **Trip name:** built by code from the answers, e.g. "Upper Pines, Jun 10–17"
    (`Watch.nickname`). The user can edit it on the review screen. It must not contain
    names, phone numbers or health details: it is the only Watch detail the Notifier's LLM
    sees.

## 2. Your hiking

**Q11. About how far can you comfortably hike in one day?**
- Choices: 1–2 miles · 3–5 miles · 6–8 miles · 9–12 miles · More than 12 miles · I'm not sure
- Saves to: `profile.max_daily_miles` (see [Fitness mapping](#fitness-mapping))

**Q11b. Which sounds most like you?** *(fallback)*
- Ask when: Q11 = "I'm not sure"
- Choices:
  - I prefer short, easy walks.
  - I can walk a few miles comfortably.
  - I can handle longer walks and some hills.
  - I'm comfortable on long, hard hikes.
- Saves to: `profile.max_daily_miles` (from the fallback column in the mapping), and tell
  the user on the review screen that we estimated it.

**Q12. How do you feel about hiking uphill?**
- Choices:
  - I'd rather stay on flat trails.
  - Small hills are okay.
  - Moderate hills are fine.
  - Steep climbs are fine.
- Saves to: `profile.max_daily_climb_ft` (see [Fitness mapping](#fitness-mapping))

## 3. Emergency contacts

Show first: "If you don't check in after a hike, we'll text the people you add here. We
never call rescue services. That's up to your contact or you."

**Q13. Who should we contact if you don't check in after a hike? What's their name?**
- Choices: *(free text)*
- Saves to: `contacts[0].name`
- Ask when: always. At least one contact is needed (see open question O1).

**Q14. How do you know them?**
- Choices: Parent · Spouse or partner · Brother or sister · Other family · Friend · Other
- Saves to: `contacts[n].relationship`

**Q15. What's their mobile number?**
- Choices: *(phone number)*
- Saves to: `contacts[n].phone`
- Check: valid **US** mobile number, stored as `+12075551234`. Non-US numbers are not
  supported in v1 (see the [Known limits](#known-limits)).

**Q16. Have you told them they're your emergency contact?**
- Choices: Yes, they know · Not yet, I'll tell them before the trip
- Saves to: `contacts[n].informed`
- If "Not yet": remind the user before the trip starts. A text from an unknown number
  could be ignored.

**Q17. Would you like to add a second emergency contact?**
- Ask when: only one contact has been added.
- Choices: Yes · No
- If Yes: ask Q13–Q16 again for `contacts[1]`. Two contacts at most.

## 4. Review and save

**Q18. Here's everything you told us. Does it look right?**
- Always shown. The user confirms before anything is final.
- Shows every answer, plus the defaults from Q10 (night alerts, trip name) and any
  estimate from Q11b.
- Each line has its own **Change** button. Changing one answer re-asks that question and
  any follow-ups that depend on it (e.g. a new park re-asks the campground). No other answers
  are lost.
- Choices: Looks good, save it · Change something

---

## Rules for the Intake agent

1. One question per message. Plain words, no jargon (no "loop", "site type", "ID").
2. Use choices wherever possible. Free text is only for names, phone numbers, emails and
   the trip name.
3. Show a follow-up only when it applies (the Q3 branch, Q4 depends on Q2, Q7, Q11b, Q17).
4. Changing one answer never loses the others. Answers are saved as they are given, so a
   restart resumes at the next unanswered question.
5. Code checks every answer (dates, phone numbers, stay limits, people). The LLM only words
   the question and explains why an answer didn't pass.
6. Intake never books, pays or contacts anyone. It only saves the profile and the Watch.
7. Only ask for what something uses. Fitness and contact details never go into the Watch or
   into any prompt that doesn't need them (CLAUDE.md, "Context management").

## Fitness mapping

> **⚠ Placeholder numbers, not confirmed.** These were picked to get started, with no source
> behind them. Safety and the Planner rely on them, so **Supriya must sign off or replace them
> with sourced values** before they are used in planning or safety checks (O2).

| Q11 answer | `max_daily_miles` |
|---|---|
| 1–2 miles | 2 |
| 3–5 miles | 5 |
| 6–8 miles | 8 |
| 9–12 miles | 12 |
| More than 12 miles | 15 |
| I'm not sure → Q11b | short, easy walks 2 · a few miles 5 · longer walks 8 · long, hard hikes 12 |

| Q12 answer | `max_daily_climb_ft` |
|---|---|
| Flat trails | 300 |
| Small hills | 1,000 |
| Moderate hills | 2,000 |
| Steep climbs | 3,500 |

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

- **The limits are park-wide, not per campground.** In Yosemite, 7 nights is the most across
  all Valley and Wawona campgrounds together (`stay_limit_peak_scope`). In Acadia, 14 nights
  is across all Acadia campgrounds. A Watch on two campgrounds still gets one limit.
- **Peak season is stored as text** (e.g. "Friday of Memorial Day weekend – Columbus Day"),
  so code can't compare a date against it yet. Requested as real dates on Hussain's data
  pull request (#2). Until then, the stay-limit check works out the dates itself.

## Known limits

- **US phone numbers only.** Emergency contacts and text alerts need a US mobile number.
  Many Yosemite visitors come from abroad, so international numbers are a likely later
  improvement. Out of scope for the class demo.
- **Not yet tried by real users.** Before Fri Nov 13, two people who aren't on the team
  should click through the questions. Note where they hesitate or misread a question, and
  log the fixes in `docs/IMPROVEMENTS.md`.

---

## What changed

### Draft 3 (this version)

| Change | Why |
|---|---|
| Trip questions moved first, emergency contacts after hiking | The campsite alert is why people come. Contacts are only needed before planning. |
| Removed "How often do you go hiking?" | Nothing used the answer. We only ask for data we use. |
| Fitness level is now a fallback (Q11b), shown only for "I'm not sure" | It measured the same thing as miles per day. |
| Night alerts and trip name are defaults on the review screen, not questions | Most people accept the default, so they don't need their own screen. |
| Accessible site is a checkbox on the tent/RV screen | One fewer screen. |
| "Fewest nights" is skipped for 1-night trips | The only possible answer is 1. |
| Party-size check reads the cap from the data | No hard-coded 6. |
| Fitness numbers marked as unconfirmed placeholders | No source yet, and Safety depends on them. |
| Added Known limits (US-only numbers, user test still to do) | Be clear about what v1 doesn't cover. |

The result: 23 questions became 18 at most, plus one fallback.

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
- **Supriya (fitness info for Safety):** still open (O2, O7, O8).

## Open questions

- **O1 (team, Supriya):** Should one emergency contact be *required*? This draft says yes. If
  not, what does the check-in step do for a user with no contacts?
- **O2 (Supriya, Planner):** Are miles per day and climb per day enough for the Safety
  checker? Please confirm or replace the placeholder numbers in the
  [Fitness mapping](#fitness-mapping), ideally with a source.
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
- **O7 (Supriya):** Should we ask "Will you hike alone or with others?" Hiking alone is a
  real risk factor. Proposed wording: *"Will you usually hike alone or with others?"*
  (Alone · With others · It depends). It would go in section 2 only if Safety uses it.
- **O8 (Supriya):** Altitude. Yosemite Valley is about 4,000 ft and many trails climb much
  higher, so a beginner may struggle more than the miles suggest. Is that a Safety rule on
  the trail data, or does Intake need to ask something (e.g. "Have you hiked at high
  altitude before?")?
