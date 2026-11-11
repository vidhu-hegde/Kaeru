# Intake agent — questions (Draft 2)

**Owner:** Sahana Jay · **Workstream:** Planning and memory · **Due:** Fri Nov 13
**Status:** Draft 2, waiting for team input (see [Open questions](#open-questions))

Intake builds the user's profile, fitness info, emergency contacts and, if they have no
booking yet, a campsite **Watch**. It asks **one question at a time**, in plain words, and
offers choices wherever it can.

Draft 2 checks Draft 1 against the shared data formats on `feat/contracts` (schema 1.0.0)
and Hussain's campground data on `hussain/ridb-data`. The changes are listed under
[What changed from Draft 1](#what-changed-from-draft-1).

## How to read this doc

Each question lists:

- **Choices:** what the user sees. *(free text)* means a typed answer.
- **Saves to:** where the answer goes. `Watch.*` and `Reservation.*` are shared formats.
  `profile.*` and `contacts.*` belong to Intake and user memory (not shared formats yet).
- **Ask when:** shown only when this holds. If nothing is listed, it is always asked.
- **Check:** done by code, never by the LLM. If a check fails, explain why in plain words
  and ask the same question again.

---

## 1. About you

**Q1. What should we call you?**
- Choices: *(free text)*
- Saves to: `profile.display_name`

**Q2. How often do you go hiking?**
- Choices: Rarely or never · A few times a year · Once or twice a month · Every week ·
  Several times a week
- Saves to: `profile.hike_frequency`

**Q3. How would you describe your fitness right now?**
- Choices:
  - Beginner: I prefer short, easy walks.
  - Moderate: I can walk a few miles comfortably.
  - Good: I can handle longer walks and some hills.
  - Very good: I'm comfortable on long, hard hikes.
- Saves to: `profile.fitness_level`

**Q4. About how far can you comfortably hike in one day?**
- Choices: 1–2 miles · 3–5 miles · 6–8 miles · 9–12 miles · More than 12 miles · I'm not sure
- Saves to: `profile.max_daily_miles` (the top of the range, see [Fitness mapping](#fitness-mapping))
- If "I'm not sure": use the default for the Q3 answer, and tell the user we did.

**Q5. How do you feel about hiking uphill?**
- Choices:
  - I'd rather stay on flat trails.
  - Small hills are okay.
  - Moderate hills are fine.
  - Steep climbs are fine.
- Saves to: `profile.max_daily_climb_ft` (see [Fitness mapping](#fitness-mapping))

## 2. Emergency contacts

These are the people we text if you don't check in after a hike. We don't contact rescue
services. That stays with your contact or with you.

**Q6. Who should we contact if you don't check in after a hike? What's their name?**
- Choices: *(free text)*
- Saves to: `contacts[0].name`
- Ask when: always. At least one contact is needed (see open question O1).

**Q7. How do you know them?**
- Choices: Parent · Spouse or partner · Brother or sister · Other family · Friend · Other
- Saves to: `contacts[n].relationship`

**Q8. What's their mobile number?**
- Choices: *(phone number)*
- Saves to: `contacts[n].phone`
- Check: valid US mobile number. Store it in E.164 format (`+12075551234`).

**Q9. Have you told them they're your emergency contact?**
- Choices: Yes, they know · Not yet, I'll tell them before the trip
- Saves to: `contacts[n].informed`
- If "Not yet": remind the user before the trip starts. A text from an unknown number
  could be ignored.

**Q10. Would you like to add a second emergency contact?**
- Choices: Yes · No
- Ask when: only one contact has been added.
- If Yes: ask Q6–Q9 again for `contacts[1]`. Two contacts at most.

## 3. Your campsite

**Q11. Which park are you visiting?**
- Choices: Yosemite National Park · Acadia National Park
- Saves to: `trip.park` (the park also sets the time zone; we never ask for it)

**Q12. Do you already have a campsite booked?**
- Choices:
  - Yes, I have a booking.
  - No, I want TrailMate to watch for an opening.
- If Yes: go to the **Confirmation Reader** (paste the booking email). It fills
  `Reservation`, and the user confirms each field. Skip Q13–Q21.
- If No: continue with Q13 to build a `Watch`.

**Q13. Which campground would you like? You can pick more than one.**
- Choices (multi-select):
  - Yosemite: Upper Pines · North Pines · Either one is fine
  - Acadia: Blackwoods · Seawall · Either one is fine
- Saves to: `Watch.campground_ids`
  (Upper Pines 232447 · North Pines 232449 · Blackwoods 232508 · Seawall 234674)
- Tip to show: "Picking both gives you a better chance of getting a site."

**Q14. What day would you like to arrive?**
- Choices: *(date picker)*
- Saves to: `Watch.start_date` (the first night)
- Check: the date is in the future and the campground is open that day
  (`closed_from` / `closed_to` in `data/clean/campgrounds.csv`).

**Q15. What day would you like to leave?**
- Choices: *(date picker)*
- Saves to: `Watch.end_date` (departure day, so nights = leave − arrive)
- Check: after the arrival date, and within the stay limit (see [Stay limits](#stay-limits)).

**Q16. If we can't find a site for the whole trip, what's the fewest nights you'd take?**
- Choices: 1 night · 2 nights · 3 nights · … · All of them *(only up to the trip length)*
- Saves to: `Watch.min_nights`
- Check: no more than the number of nights from Q14–Q15 (the Watch format rejects anything
  higher).

**Q17. How many people are coming, including you?**
- Choices: 1 · 2 · 3 · 4 · 5 · 6
- Saves to: `Watch.filters.min_people`
- Check: 6 or fewer. If more, say "Most sites hold 6 people. Larger groups need a group
  site or more than one site," and ask again.

**Q18. What will you be sleeping in?**
- Choices: A tent · An RV, van or trailer · Either is fine
- Saves to: `Watch.filters.site_types` (see [Site type mapping](#site-type-mapping))

**Q19. Do you need a wheelchair-accessible campsite?**
- Choices: Yes · No
- Saves to: `Watch.filters.accessible` (Yes → `true`; No → `null`, which means any site)

**Q20. How should we tell you when a campsite opens up?**
- Choices: Text message · Email
- Then ask for the number or email address.
- Saves to: `contacts.self` (the Watch keeps only the ID, `Watch.contact_ref`)

**Q21. Can we text you about openings at night?**
- Choices:
  - Yes, anytime. Openings go fast.
  - No, not between 10 pm and 7 am.
- Saves to: `Watch.quiet_hours` (No → 22:00–07:00 in the park's time zone; Yes → `null`)
- Tell the user: "This is only for campsite alerts. If you miss a hike check-in, we alert
  your emergency contacts right away, at any hour."

**Q22. Give this trip a short name so you can spot it in alerts.**
- Choices: *(free text)*. Suggest one, such as "Upper Pines, June 10–17".
- Saves to: `Watch.nickname`
- Note: the nickname is the only Watch detail the Notifier's LLM sees, so it must not include
  names, phone numbers or health details.

## 4. Review and save

**Q23. Here's everything you told us. Does it look right?**
- Always show the summary. It isn't optional: the user confirms before anything is saved.
- Each answer has its own **Change** button. Changing one answer re-asks that question
  (and any follow-ups that depend on it, e.g. a new park re-asks the campground). No other
  answers are lost.
- Choices: Looks good, save it · Change something

---

## Rules for the Intake agent

1. One question per message. Plain words, no jargon (no "loop", "site type", "ID").
2. Use choices wherever possible. Free text is only for names, numbers, emails and the nickname.
3. Show a follow-up only when it applies (Q10, Q12 branch, Q13 choices depend on Q11).
4. Changing one answer never loses the others. Answers are saved as they are given, so a
   restart resumes at the next unanswered question.
5. Code checks every answer (dates, phone numbers, stay limits, people). The LLM only words
   the question and explains why an answer didn't pass.
6. Intake never books, pays or contacts anyone. It only saves the profile and the Watch.
7. Fitness and contact details never go into the Watch or into any prompt that doesn't need
   them (CLAUDE.md, "Context management").

## Fitness mapping

The planner needs numbers, and numbers come from code, not the LLM. **These are proposed
defaults for Supriya and the Planner to confirm.**

| Q4 answer | `max_daily_miles` |
|---|---|
| 1–2 miles | 2 |
| 3–5 miles | 5 |
| 6–8 miles | 8 |
| 9–12 miles | 12 |
| More than 12 miles | 15 |
| I'm not sure | from Q3: Beginner 2 · Moderate 5 · Good 8 · Very good 12 |

| Q5 answer | `max_daily_climb_ft` |
|---|---|
| Flat trails | 300 |
| Small hills | 1,000 |
| Moderate hills | 2,000 |
| Steep climbs | 3,500 |

If Q3 and Q4 disagree a lot (e.g. "Beginner" but "More than 12 miles"), use the **lower**
value and say so in the summary.

## Site type mapping

Site types found in `data/clean/campsites.csv`. We never watch `MANAGEMENT` sites (staff use)
or group sites.

| Q18 answer | `Watch.filters.site_types` |
|---|---|
| A tent | `STANDARD NONELECTRIC`, `TENT ONLY NONELECTRIC`, `WALK TO` |
| An RV, van or trailer | `STANDARD NONELECTRIC`, `RV NONELECTRIC` |
| Either is fine | `STANDARD NONELECTRIC`, `TENT ONLY NONELECTRIC`, `WALK TO`, `RV NONELECTRIC` |

Notes: North Pines has no tent-only sites, and `WALK TO` sites are only at Seawall. Whether
an RV fits `STANDARD NONELECTRIC` depends on `allowed_equipment`, which is open question O5.

## Stay limits

RIDB has no stay limits. Hussain copied them by hand from the park websites into
`data/clean/campgrounds.csv` (`stay_limit_*` columns). Intake must read them from there and
never hard-code them. As of Nov 10:

| Park | Peak season | Peak limit | Year limit |
|---|---|---|---|
| Yosemite (Upper / North Pines) | May 1 – Sep 15 | 7 nights | 30 nights |
| Acadia (Blackwoods / Seawall) | Fri of Memorial Day weekend – Columbus Day | 14 nights | 30 nights |

---

## What changed from Draft 1

| Change | Why |
|---|---|
| Added Q12 "Do you already have a campsite booked?" | Users with a booking don't need a Watch. They go to the Confirmation Reader, which fills `Reservation`. |
| Q13 lets the user pick both campgrounds | `Watch.campground_ids` is a list, and more campgrounds means a better chance of an opening. |
| **Removed** "specific campsite number" (old Q15–Q16) | The Watch format has no campsite filter, only `site_types`, `min_people`, `accessible`, `loops`. See O3. |
| Added Q16 fewest nights, Q17 people, Q18 tent/RV, Q19 accessible | The Watch format needs these (`min_nights` is required, and the rest are its filters). |
| Added Q20 how to reach the user, Q21 night alerts | Draft 1 never asked how to reach the *user* (`Watch.contact_ref`). Quiet hours are part of the Watch. |
| Added Q22 trip nickname | `Watch.nickname` is required. |
| First emergency contact is required, with Q9 "Have you told them?" | The check-in safety alert doesn't work without a contact, and the contact should expect our text. See O1. |
| Q8 asks for a mobile number | Late-hiker alerts go by text (`Alert.channel = sms`). |
| Review is always shown (Q23) | The project rules have the user confirm before saving. Optional review made that skippable. |
| Added code checks for dates, season, stay limit and people | Numbers and rules come from code and data, not the LLM. |
| Added fitness and site type mappings | Planner and Safety need numbers, not labels. |

## Draft 1's team questions: what we found

- **Francesca (Watch / Reservation fields):** answered by `schemas/watch.py` and
  `schemas/reservation.py` on `feat/contracts`. The Watch requires `nickname`,
  `campground_ids`, `start_date`, `end_date`, `min_nights` and `contact_ref`. Filters and
  quiet hours are optional. Reservation is filled by the Confirmation Reader, not these
  questions.
- **Hussain (campsite numbers, stay limits):** every campsite has a `site_name` (100% filled in
  RIDB), so the data could support it, but the Watch format has no field for it (O3). Stay
  limits are in `campgrounds.csv` (table above).
- **Supriya (fitness info for Safety):** still open (O2).

## Open questions

- **O1 (team, Supriya):** Should one emergency contact be *required*? This draft says yes. If
  not, what does the check-in step do for a user with no contacts?
- **O2 (Supriya, Planner):** Are miles per day and climb per day enough for the Safety
  checker? Do we also want health conditions, or "hiking alone vs. with others"? Health
  info is sensitive, so it's left out until Safety says it needs it. Please confirm the
  numbers in the fitness mapping.
- **O3 (Francesca, Hussain):** Do we want a specific-campsite option? It would need a new
  `Watch.filters.site_names` field (schema change: version bump plus contracts owner
  approval). Otherwise we drop it for v1. *Suggestion: drop it for v1.*
- **O4 (answered):** Party size is capped at 6. Every non-group, non-staff site in all four
  campgrounds has `max_people` = 6 in `campsites.csv` (Nov 10 data). Q17 still reads the
  cap from the data, not a hard-coded number.
- **O5 (Hussain):** For "RV, van or trailer", do we filter on `site_type` alone or also on
  `allowed_equipment` and `max_vehicle_length_ft`? If we use length, we also need to ask
  for the RV's length.
- **O6 (Francesca / user memory):** `profile` and `contacts` aren't shared formats yet. Do
  they stay inside Intake and memory, or become a `UserProfile` format? Safety and the
  Check-in timer will need to read them.
