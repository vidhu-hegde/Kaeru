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
- the shared data formats on `feat/contracts` (PR #4, schema **2.0.0**), including the
  `UserProfile` and `Contact` formats Francesca is adding there for O6 and O9
- Hussain's campground data on `hussain/ridb-data`

Changes are listed under [What changed](#what-changed).

## How to read this doc

Each question lists:

- **Choices:** what the user sees. *(free text)* means a typed answer.
- **Saves to:** where the answer goes. All are shared formats (PR #4, schema 2.0.0):
  `Watch`, `Reservation`, `UserProfile` (read by the Planner and Safety) and `Contact`
  (read only by the Notifier and Check-in Monitor). `trip.*` is the Orchestrator's trip record.
- **Ask when:** shown only when this holds. If nothing is listed, it is always asked.
- **Check:** done by code, never by the LLM. If a check fails, explain why in plain words
  and ask the same question again.

## Order and length

**23 questions at most.** Most users see fewer: people with a booking skip Q4–Q9b, and
Q7, Q9b, Q15 and Q20 show only when they apply. Q9b is only for people sleeping in a
vehicle or trailer, so tent campers see 22 at most.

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
- Saves to: `UserProfile.display_name`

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
- **Trip ID:** Intake creates the `trip_id` when the trip starts (right after Q2). The
  Confirmation Reader reuses it for `Reservation.trip_id`, and a Watch made in Q4–Q11 gets
  the same `Watch.trip_id`. A user who books later from a watch keeps the same trip. See
  [From a watch to a booking](#from-a-watch-to-a-booking).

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
- Check: the date is in the future, then the campground's season from **every closure the
  park has announced** (`data/clean/campground_closures.csv`, Hussain, #94), plus the next
  one in `campgrounds.csv` (`closed_from` / `closed_to`). Checking all of them means a short
  storm closure announced before the winter one can't make the winter look open. The check
  has three answers:
  - **Closed:** an announced closure covers the date. Say when it reopens (the end of that
    closure, following any that run back to back) and ask again. If the park hasn't
    announced a reopening date (no end date), every date from the start on is closed, and
    the message says "The park hasn't said when it reopens." instead of a date.
  - **Unknown:** an announced closure is seasonal (30 days or longer, like the winter
    closures) and the date is in the same part of the year one year later, or after that
    (e.g. North Pines is closed Oct 26, 2026 – Apr 21, 2027, so Oct 26, 2027 or later
    is unknown). The park hasn't announced that season yet. Keep the date, and tell the
    user "The park hasn't announced its dates for then yet. We'll keep watching, but check
    with the park before you go."
  - **Open:** anything else. A closure shorter than 30 days is a one-off (a storm or
    repairs), not a season: the campground is open before and after it, and the same
    dates next year are open too (e.g. Upper Pines, open all year, closed for a storm
    Nov 18–20, 2026: Nov 21, 2026 and Nov 18, 2027 are both open).
  - Hussain's weekly data refresh (due Nov 24) keeps these dates current.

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
- Choices: A tent · A camper van or pickup camper · An RV or motorhome · A trailer or
  pop-up · A fifth wheel
- On the same screen, a checkbox: **"I need a wheelchair-accessible site."**
- Saves to: `Watch.filters.site_types` and `Watch.filters.equipment` (see
  [Site type mapping](#site-type-mapping)), and `Watch.filters.accessible` (checked →
  `true`; unchecked → `null`, which means any site)
- Why the site's allowed equipment matters too: 21 of the 286 bookable "standard" sites don't
  allow RVs, and 5 don't allow tents (`allowed_equipment` in `campsites.csv`). Filtering on
  site type alone would alert people about sites they can't use.

**Q9b. About how long is your vehicle or trailer?**
- Ask when: Q3 = No, and Q9 is not "A tent"
- Choices: Under 20 ft · 20–24 ft · 25–30 ft · 31–35 ft · Over 35 ft · I'm not sure
- Saves to: `Watch.filters.vehicle_length_ft` (top of the range: 20 · 24 · 30 · 35 · 40;
  `null` if not sure, which means no length filter)
- Why: every bookable RV and standard site has a `max_vehicle_length_ft` (18 to 40 ft). It
  matters: a 35 ft RV fits only 50 of the 139 RV sites.
- If "I'm not sure": don't filter on length, and tell the user "Some sites may be too short
  for your vehicle. Check the site's length before you book."
- If "Over 35 ft": tell the user "Only a few sites fit vehicles this long, so openings may
  be rare."

**Q10. What's your mobile number?**
- Ask when: **always** (everyone, booked or not). It's kept for texts on a paid SMS account
  (check-in reminders and campsite openings; Supriya, #29). It also turns on the "not your
  own number" check for their contacts. Email is the only live channel for now (#84), so the
  wording never promises a text (Francesca, #97).
- Wording:
  - Watch users: "What's your mobile number? Alerts come by email for now. We keep your
    number so we can also text you about a campsite opening and remind you to check in after
    each hike once texts are turned on."
  - People with a booking: "What's your mobile number? Alerts come by email for now. We keep
    your number so we can also text you a reminder to check in after each hike once texts
    are turned on."
- Choices: *(phone number)*
- Saves to: `Contact.phone` with `role = "self"` (a Watch keeps only its ID,
  `Watch.contact_ref`)
- Check: valid US mobile number, stored as `+12075551234`.

**Q11. What's your email address?**
- Ask when: always (#84). The text depends on Q3:
  - Q3 = No: "We'll email you when we find a campsite opening, and remind you to check in
    after each hike."
  - Q3 = Yes: "We'll email you a reminder to check in after each hike."
- Choices: *(email)*
- Saves to: `Contact.email` on the same `role = "self"` contact
- Check: valid email address.
- Why always: **email is the channel that reaches people now.** A free Twilio trial can't
  send our alerts (Twilio error 572006: trial accounts only send fixed templates, and ours
  are custom text; Francesca, #83 and #84). So someone with a booking needs an email for
  the check-in reminder, not only someone watching for a campsite. Texts still go out too
  when a paid account is set up.
- **Not asked; set by default and shown on the review screen (Q21):**
  - **Night alerts:** no campsite texts between 10 pm and 7 am in the park's time zone
    (`Watch.quiet_hours`). Emails still arrive right away: quiet hours only hold back texts
    (`notifier/policy.py`). The user can change it on the review screen, where the question
    says so: "Emails about campsite openings arrive right away, day or night. Once texts are
    turned on, can we text you about openings at night too?" (Francesca, #97). Show with it:
    "This is only for campsite alerts. If you miss a hike check-in, we alert your emergency
    contacts right away, at any hour."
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
- Saves to: `UserProfile.experience` (`rarely` · `few_per_year` · `monthly` · `weekly`)
- Used by: the fitness band ("Rarely or never" moves it down one step) and the Safety
  Guard's difficulty-vs-fitness check.

**Q13. How would you describe your fitness right now?**
- Choices:
  - I prefer short, easy walks.
  - I can walk a few miles comfortably.
  - I can handle longer walks and some hills.
  - I'm comfortable on long, hard hikes.
- Saves to: `UserProfile.fitness_level` (`beginner` · `moderate` · `good` · `very_good`)

**Q14. What's the longest hike you've done in the last 6 months?**
- Choices: Under 2 miles · 2–5 miles · 5–8 miles · 8–12 miles · More than 12 miles ·
  I haven't hiked in the last 6 months
- Saves to: `UserProfile.recent_longest_miles`, the **middle** of the range: Under 2 → 1 ·
  2–5 → 3.5 · 5–8 → 6.5 · 8–12 → 10 · More than 12 → 12 (open-ended: its lower bound) ·
  none → `null`. Not the top of the range: that overrated fitness, e.g. 2 flat miles picked
  as "2–5 miles" counted as 5 and could move a beginner up to harder hikes (Supriya, #29).

**Q15. About how much uphill did that hike have?**
- Ask when: Q14 is not "I haven't hiked in the last 6 months"
- Choices:
  - Mostly flat
  - Some small hills
  - A long climb (about 1,000–2,000 ft)
  - A big climb (more than 2,000 ft)
  - I'm not sure
- Saves to: `UserProfile.recent_climb_ft`: Mostly flat → 300 · Some small hills → 800 · A
  long climb → 1,500 (middle of 1,000–2,000) · A big climb → 2,000 (open-ended: its lower
  bound) · I'm not sure → `null`

## 3. Emergency contacts

Show first: "If you don't check in after a hike, we'll email the people you add here, along
with your hike plan. They don't need an account. We never call rescue services. That's up
to your contact or you."

**What a contact receives, and privacy.** The hike plan is location data, so a contact gets
only the minimum needed to find you: the trail, trailhead, start time and expected return.
No live location, no other trips and no health details. The plan and contact messages are
deleted after the trip, like all trip location data (CLAUDE.md). Show the user one line about
this on the Q16 screen: "They'll only get this hike's plan, and we delete it after your trip."

**Q16. Who should we contact if you don't check in after a hike? What's their name?**
- Choices: *(free text)*
- Saves to: `Contact.name` with `role = "emergency"`
- Ask when: always. **One emergency contact is required** (decided, O1): the late-hiker
  alert does nothing without one. The user can't finish this section without adding one.

**Q17. How do you know them?**
- Choices: Parent · Spouse or partner · Brother or sister · Other family · Friend · Other
- Saves to: `Contact.relationship`

**Q18. What's their mobile number?**
- Choices: *(phone number)*
- Saves to: `Contact.phone`
- Check: valid **US** mobile number, stored as `+12075551234`. Non-US numbers are not
  supported in v1 (see the [Known limits](#known-limits)).

**Q18b. What's their email address? If you're late back from a hike, this is where we'll send the alert.**
- Always asked for every emergency contact (#84).
- Choices: *(email)*
- Saves to: `Contact.email` on the `role = "emergency"` contact
- Check: valid email address, not the user's own email from Q11 (the alert must reach
  someone who isn't on the hike), and for a second contact not the first contact's email.
  Capitals don't matter.
- Why: email is the channel that reaches people now (see Q11), so without it the late-hiker
  alert, the project's most important feature, can't reach anyone. The phone (Q18) is still
  kept for texts on a paid account.

**Q19. Have you told them they're your emergency contact?**
- Choices: Yes, they know · Not yet, I'll tell them before the trip
- Saves to: `Contact.informed`
- If "Not yet": remind the user before the trip starts. An alert they aren't expecting
  could be ignored.

**Q20. Would you like to add a second emergency contact?**
- Ask when: only one contact has been added.
- Choices: Yes · No
- If Yes: ask Q16–Q19 (with Q18b) again for a second `role = "emergency"` contact.
- Check: **two emergency contacts at most.** The `Contact` format doesn't enforce this, so
  Intake does.

## 4. Review and save

**Q21. Here's everything you told us. Does it look right?**
- Always shown. The user confirms before anything is final.
- Shows every answer, plus the defaults from Q11 (night alerts, trip name).
- Each line has its own **Change** button. Changing one answer re-asks that question and
  any follow-ups that depend on it (e.g. a new park re-asks the campground, new dates
  re-ask the fewest nights). No other answers are lost.
- Choices: Looks good, save it · Change something

## From a watch to a booking

A user who started with a Watch (Q3 = No) books the site later, outside TrailMate, and comes
back with the booking email. Intake doesn't re-ask anything: the profile and contacts are
already saved, and the trip keeps its `trip_id`.

| Step | What happens | Trip status |
|---|---|---|
| 1 | The Watch is active. | `watching` |
| 2 | The Monitor finds an opening and the Notifier alerts the user (email; text too on a paid SMS account). | `opening_found` → `awaiting_booking` |
| 3 | The user books on Recreation.gov themselves. TrailMate never books. | `awaiting_booking` |
| 4 | The user comes back and taps **"I booked a site"** on their trip, then pastes or forwards the booking email. | → `reading_email` |
| 5 | The Confirmation Reader reads it into `Reservation` (same `trip_id`), and the user confirms each field. | `awaiting_confirmation` → `confirmed` |
| 6 | Code sets the Watch to `active = false`, so no more alerts for this trip. | `confirmed` → `planning` |

- **Booked without our alert:** a user can also tap "I booked a site" while still `watching`
  (they found a site on their own). That goes straight from `watching` to `reading_email`.
- **The opening was gone:** if the user couldn't book in time, they tap "It was gone" and the
  trip goes back to `watching`, with the Watch still active.
- **Booking doesn't match the Watch:** if the confirmed dates or campground differ from the
  Watch, that's fine. The booking wins and the Watch is turned off. The user is told once:
  "We've stopped watching for this trip, because you have a booking."

---

## Rules for the Intake agent

1. One question per message. Plain words, no jargon (no "loop", "site type", "ID").
2. Use choices wherever possible. Free text is only for names, phone numbers and emails.
3. Show a follow-up only when it applies (the Q3 branch, Q4 depends on Q2, Q7, Q9b, Q15, Q20).
4. Changing one answer never loses the others. Answers are saved as they are given, so a
   restart resumes at the next unanswered question.
5. Code checks every answer (dates, season, trip length, phone numbers, stay limits, people). The
   LLM only words the question and explains why an answer didn't pass.
6. Intake never books, pays or contacts anyone. It only saves the profile and the Watch.
7. Only ask for what something uses. Fitness and contact details never go into the Watch or
   into any prompt that doesn't need them (CLAUDE.md, "Context management").

## Fitness mapping

**Decided (O2): Intake uses Supriya's fitness rule** (`fitness_per_hike` and `fitness_per_day`
in `agents/safety/RULES.md`). It replaces the earlier placeholder miles-and-climb table. The
Planner picks hikes with the **same band** Safety checks, so it never proposes a hike Safety
will flag. Intake only collects the answers; it doesn't work out the band.

In short (the rules file is the reference, not this summary):

- **Difficulty score** of a hike: the NPS Shenandoah rating, `sqrt(2 × climb_ft × miles)`
  (`difficulty_score` in `trails.csv`, plus the winter access walk where it applies).
- **The hiker's band** on the ladder 50 → 100 → 150 → 200 → no limit:
  1. Fitness level (Q13): `beginner` 50 · `moderate` 100 · `good` 150 · `very_good` no limit
  2. Experience (Q12): "Rarely or never" moves down one step (beginners stay at 50)
  3. Recent hike (Q14–Q15): if its score is above the band, move up one step, never more.
     Skipped if either answer is "I'm not sure" or "I haven't hiked".
- **A whole day** can be one step harder than a single hike (top 200; `very_good` has no limit).

**Show it on the review screen (Q21)** in plain words, using the band's NPS category:

| Band | Shown as |
|---|---|
| 50 | "We'll plan easy hikes." |
| 100 | "We'll plan hikes up to moderate." |
| 150 | "We'll plan hikes up to moderately hard." |
| 200 | "We'll plan hikes up to hard." |
| No limit | "We'll plan hikes of any difficulty." |

The user can't type a different level. They change their answers instead, which keeps the
band coming from code.

## Site type mapping

Site types and equipment values found in `data/clean/campsites.csv`. We never watch
`MANAGEMENT` sites (staff use) or group sites.

A site matches only when **all three** hold:
1. its `site_type` is in the user's list,
2. its `allowed_equipment` includes **at least one** of the user's equipment values, and
3. if Q9b gave a length, its `max_vehicle_length_ft` is at least that length.

| Q9 answer | `site_types` | `equipment` (any of) |
|---|---|---|
| A tent | `STANDARD NONELECTRIC`, `TENT ONLY NONELECTRIC`, `WALK TO` | `Tent`, `SMALL TENT`, ``LARGE TENT OVER 9X12` `` |
| A camper van or pickup camper | `STANDARD NONELECTRIC`, `RV NONELECTRIC` | `CARAVAN/CAMPER VAN`, `PICKUP CAMPER` |
| An RV or motorhome | `STANDARD NONELECTRIC`, `RV NONELECTRIC` | `RV` |
| A trailer or pop-up | `STANDARD NONELECTRIC`, `RV NONELECTRIC` | `Trailer`, `POP UP` |
| A fifth wheel | `STANDARD NONELECTRIC`, `RV NONELECTRIC` | `FIFTH WHEEL` |

Notes:
- North Pines has no tent-only sites, and `WALK TO` sites are only at Seawall.
- The equipment values are spelled exactly as in the data, including the stray backtick in
  ``LARGE TENT OVER 9X12` ``. Code should compare them exactly, not by guessing.
- **Saved in the Watch (O9, decided).** Francesca is adding `Watch.filters.equipment` (a site
  matches if it allows any listed value, compared exactly as written) and
  `Watch.filters.vehicle_length_ft` (the site's max length must be at least this) in PR #4.
  If the user gave a length and a site's length is unknown, the site doesn't match. That's
  safe: all 220 sites with an unknown length are tent-only.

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
- **Intake can only check one trip.** The limits count all of a person's nights in the park,
  including bookings TrailMate can't see. So Intake checks only that *this* trip is within
  the limit. v1 trips are 1 to 4 nights, under every peak limit, so this check always
  passes for now. If the trip is in peak season, Intake shows a reminder instead: "The park
  allows 7 nights in peak season, counting all your stays in Yosemite Valley and Wawona."
  It can't check the yearly 30-night limit either.
- **Peak season is stored as text** (e.g. "Friday of Memorial Day weekend – Columbus Day"),
  so code can't compare a date against it yet. Requested as real dates on Hussain's data
  pull request (#2). Until then, the stay-limit check works out the dates itself.

## Known limits

- **Campsite openings come from saved data in the demo, not the live site.** Recreation.gov's
  `robots.txt` asks automated tools not to use its availability endpoint, so the team decided
  not to poll it (ADR 006, #38). The Monitor replays real answers saved on Nov 13 plus clearly
  labelled test cancellations. Intake says so in plain words when a watch is saved, and Q10
  doesn't promise alerts "the moment" a site opens.

- **One hiker per trip.** v1 plans hikes for the user only (group trips are planned for v3).
  Q8 asks how many people are staying only so the campsite fits everyone.
- **Trips of 1 to 4 nights**, day hikes only (no overnight backpacking).
- **No specific campsite.** A Watch covers whole campgrounds, not one site (O3).
- **Stay limits are checked for one trip only.** TrailMate can't see the user's other
  bookings in the park.
- **Email is the only live channel.** A free Twilio trial can't send our alerts at all (error
  572006: trial accounts only send fixed templates; Francesca, #83 and #84), and we chose
  not to pay. So every alert, including the late-hiker alert to emergency contacts, goes by
  email for the demo, and Intake asks everyone for one (Q11, Q18b). Phone numbers (Q10, Q18)
  are still asked, for texts on a paid account.
- **US phone numbers only.** Emergency contacts and text alerts need a US mobile number.
  Many Yosemite visitors come from abroad, so international numbers are a likely later
  improvement. Out of scope for the class demo.
- **Not yet tried by real users.** Before Fri Nov 13, two people who aren't on the team
  should click through the questions. Note where they hesitate or misread a question, and
  log the fixes in `docs/IMPROVEMENTS.md`.

---

## What changed

### After issue #84: email is the only live channel (this version)

| Change | Why |
|---|---|
| New Q18b: an email for every emergency contact | The late-hiker alert goes by email now, so a contact with only a phone can't be reached (Francesca, #84). |
| Q11 (your email) asked of everyone, not only with a campsite watch | A user with a booking needs it for the check-in reminder (#84). |
| Q11 wording: no more "in case a text doesn't come through" | Email is the main channel, not a backup (Vidhatri, #84). |
| Known limits: "Twilio trial" replaced by "Email is the only live channel" | The trial can't send our alerts at all (#83). |
| No question or message promises a text: Q10 (phone), the night-alerts setting, the "watch is set" message and the contacts intro | Email is the only live channel; quiet hours only hold back texts, emails arrive at once (Francesca, #97). |

The result: 23 questions at most, 22 for tent campers.

### After Supriya's safety rules and Francesca's answer

| Change | Why |
|---|---|
| Fitness mapping now points to Supriya's `fitness_per_hike` / `fitness_per_day` band; placeholder miles-and-climb table removed | O2, decided in `agents/safety/RULES.md`. One band for the Planner and Safety means they never disagree. |
| Review screen shows the band in plain words ("We'll plan hikes up to moderate.") | Same plain-language rule as the questions. |
| Closed O8: altitude is a safety rule on trail data | Supriya's `altitude` rule |
| `experience` value is `few_per_year`; closed O10 | Francesca |

### After Vidhatri's and Francesca's reviews

| Change | Asked by |
|---|---|
| Schema version is 2.0.0 (PR #4) | Francesca |
| `trip_id` created by Intake when the trip starts, reused by the Reader and the Watch | Francesca |
| Answers save to the new shared formats: `UserProfile`, `Contact` (`role` self or emergency), `Watch.filters.equipment` and `vehicle_length_ft` | Francesca (O6, O9) |
| Kept text **and** email for campsite alerts, both at once | Francesca suggested email only as a backup. Kept both because the proposal says so and openings go fast. |
| One emergency contact is required (O1 closed) | Vidhatri |
| New section [From a watch to a booking](#from-a-watch-to-a-booking), with trip statuses | Vidhatri |
| Twilio trial limit added to Known limits (demo: verified teammates only) | Vidhatri |
| Privacy: contacts get only this hike's plan, deleted after the trip | Vidhatri |
| Intake checks the two-contact limit | Francesca |
| New O10: `few_times_a_year` vs `few_per_year` (since closed) | Found while checking #4 against #23 |

### After Hussain's review

| Change | Why |
|---|---|
| Q9 now asks the kind of vehicle (camper van, RV, trailer, fifth wheel) instead of "RV, van or trailer" | Sites list the equipment they allow. 21 of 286 standard sites don't allow RVs, and 5 don't allow tents. |
| Added Q9b, vehicle length, for vehicle campers only | A 35 ft RV fits only 50 of the 139 RV sites. "I'm not sure" skips the length filter and warns the user. |
| Site type mapping now also checks `allowed_equipment` and `max_vehicle_length_ft` | Hussain's answer to O5. Needs new Watch fields (O9). |
| Removed "Either is fine" from Q9 | Equipment filtering needs to know what the user is bringing. |
| Arrival-date check (Q5) has a third answer, "unknown" | The data only holds the next announced closure, so a date a year later can't be called open. |
| Stay limits: Intake checks this trip only, and shows a peak-season reminder | The limits count all of a person's stays in the park, and we can't see other bookings. This also corrects the earlier claim that Intake could check the yearly limit. |
| Closed O3 (specific campsite) and answered O5; added Hussain's view to O8; added O9 | Hussain's review. |

The result: 22 questions at most, 21 for tent campers.

### Checked against the proposal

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
  Watch format has no field for it, and we dropped the option for v1 (O3). Stay limits are in
  `campgrounds.csv` (table above).
- **Supriya (fitness info for Safety):** answered in `agents/safety/RULES.md` (O2, O8).

## Open questions

- **O1 (closed, decided by Vidhatri):** One emergency contact is required. The late-hiker
  alert does nothing without one. See Q16.
- **O2 (closed, decided by Supriya):** Fitness uses the NPS difficulty score and the band in
  `agents/safety/RULES.md` (`fitness_per_hike`, `fitness_per_day`). The Planner uses the same
  band. See [Fitness mapping](#fitness-mapping).
- **O3 (closed, dropped for v1):** No specific-campsite option. Hussain agreed in his review:
  every site has a `site_name`, so it could be added later, but it lowers the user's chance
  of getting an alert. Listed under [Known limits](#known-limits).
- **O4 (answered):** Party size is capped at 6. Every non-group, non-staff site in all four
  campgrounds has `max_people` = 6 in `campsites.csv` (Nov 10 data).
- **O5 (answered by Hussain):** Filter on `site_type` **and** `allowed_equipment`, plus
  `max_vehicle_length_ft` when the user gives a length. Done in Q9, Q9b and the
  [Site type mapping](#site-type-mapping). Needs O9 for alerts to use it.
- **O6 (closed, decided by Francesca on #4):** Two shared formats, kept apart on purpose.
  `UserProfile` (`user_id`, `display_name`, `experience`, `fitness_level`,
  `recent_longest_miles`, `recent_climb_ft`) is read by the Planner and Safety. `Contact`
  (`contact_id`, `user_id`, `role` = `self` or `emergency`, `name`, `relationship`, `phone`,
  `email`, `informed`) is read only by the Notifier and Check-in Monitor. Intake checks the
  two-contact limit.
- **O7 (closed, out of scope):** "Will you hike alone or with others?" v1 is one hiker per
  trip, so it's not asked. Revisit with group trips in v3.
- **O8 (closed, decided by Supriya):** Altitude is a safety rule on trail data (`altitude`:
  trail tops out at 8,000 ft or more and the hiker is a beginner). Intake doesn't ask.
- **O9 (closed, decided by Francesca on #4):** `Watch.filters.equipment` and
  `Watch.filters.vehicle_length_ft`, in the same 2.0.0 version as O6. See the
  [Site type mapping](#site-type-mapping).
- **O10 (closed, decided by Francesca):** The value is `few_per_year`. The Orchestrator and
  Safety already use it, and #4 is being updated to match.
