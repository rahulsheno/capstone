---
name: booking
description: Book flights, hotels, trains, movie tickets, or restaurant tables interactively in the visible browser up to checkout.
---
# Interactive Booking Workflow

1. Confirm the key missing details first ONLY if truly needed (origin, destination, travel date, passenger count). Reuse saved city from `USER.md` when appropriate.
2. Open the real official HTTPS site using `browser_open` (e.g., `https://www.goindigo.in/` for IndiGo, `https://www.booking.com/` for hotels, `https://in.bookmyshow.com/` for movies, `https://www.google.com/travel/flights` to compare flights).
3. Call `browser_snapshot` to inspect visible buttons, popups, inputs, calendar dates, and dropdowns.
4. Dismiss cookie/login popups if they block the form (`browser_click` or `browser_press("Escape")`).
5. Fill Origin/Destination carefully: `browser_type` → `browser_wait(800)` → `browser_snapshot` → `browser_click` the matching autocomplete suggestion.
6. Select travel date and passenger count, then click Search.
7. Wait for results (`browser_wait(1500)` → `browser_snapshot`), summarize the top options with times and prices clearly.
8. STOP at passenger details / payment / OTP / CAPTCHA and let the user complete final checkout safely in the open visible browser window.
9. Never enter or request credit card numbers, CVV, OTPs, or passwords.
