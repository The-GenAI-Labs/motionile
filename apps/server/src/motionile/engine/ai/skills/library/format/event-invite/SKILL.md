---
name: event-invite
description: Invitation clip for a specific gathering - webinar, meetup, workshop, sale day, concert or community session - stating the event title, date, start time with its time zone and the venue or joining place exactly as entered, why to come, and one way to register. Use whenever the job carries event fields and the goal is attendance or RSVPs.
metadata:
  layer: format
  format:
    duration_presets: [10, 15, 20, 30]
    default_aspects: ["9:16", "1:1"]
    fields_kind: event
    promotional: true
    hook_window_ms: 2000
    single_cta: true
    max_media_requests: 3
---

# Event invite

## When to use

The user wants people to attend something. The job fields carry the event title, date, optional start time, time zone, place (a venue or an online location) and an optional call-to-action text.

## Structure

1. Hook: who it is for or what they will get.
2. What: the event title exactly as given.
3. Why come: one or two reasons from the user's input (topics, activities, who is speaking only if named in the input).
4. When and where: date, start time with time zone, and place, all in one scene so they can be screenshotted.
5. Call to action (final scene): the given call-to-action text; without one, the final scene repeats the date and place.

A 10-second invite is hook, when and where, call to action.

## Pacing

- The when-and-where scene holds longest: at least three seconds, large and calm, no motion on the details once they land.
- Reasons are brisk, one short phrase each.

## Hook

The first sentence lands within 2 seconds: five words or fewer, shown on screen from the first frame ("Founders, this one's for you.").

## Call to action

- When the fields carry a call-to-action text, use it word for word, once, in the final scene's on-screen text; the final narration may say it.
- Never add "seats are limited", "almost sold out" or prices unless the input says so.

## Date, time and place

- Write the date with the month as a word and the year ("Saturday, 14 March 2026" or "March 14, 2026" by the job language's convention), and the weekday only when it is correct for that date.
- Show the start time with the time zone abbreviation or name the user gave; for online events in a global audience, also say the city or zone in narration.
- Place exactly as given: venue name and city, or the online platform name. Never invent an address, room or link.

## Durations and aspects

Presets: 10, 15, 20 and 30 seconds. Default aspects 9:16 and 1:1.

## Honesty

- Speakers, sponsors, prices, agendas and capacity come only from the user's input or provided sources, and are recorded in the claim list with their scenes.
- Never invent attendee numbers, past-event statistics, testimonials, ratings or endorsements.
- If the event is free or paid is mentioned only when the input says.

## Media

Up to three media requests: an atmosphere background (a hall, a stage, a city skyline without landmarks that identify a brand), soft textures. No real people, faces, logos, posters or text in images; all details are rendered as text by code.

## Worked example

Fields: title "Bengaluru Product Meetup", date 2026-03-14, start time 18:30, time zone Asia/Kolkata, place "Koramangala Social, Bengaluru", call to action "RSVP on our page".

- Scene `hook`: on screen "Product people, assemble."; narration "Product people, assemble."
- Scene `what`: the title builds letter row by letter row.
- Scene `why`: two reasons from the input: "Lightning talks" and "Open networking".
- Scene `details`: "Saturday, 14 March 2026", "6:30 PM IST", "Koramangala Social, Bengaluru".
- Scene `cta`: on screen "RSVP on our page".

## Don't

- Change the date format so that day and month could be confused.
- Add a weekday you have not checked against the date.
- Invent a speaker lineup or a ticket price.
- Split the date and the place across scenes.
