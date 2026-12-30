---
name: booking
description: Book flights, hotels, trains, movie tickets, food orders, or restaurant tables interactively in the visible browser up to checkout.
---
# Interactive Booking Workflow

1. Jump straight to the **direct ordering/booking URL** using `browser_open` (skip marketing homepages):
   - Domino's India: `https://pizzaonline.dominos.co.in/`
   - IndiGo flights: `https://www.goindigo.in/`
   - Flights comparison: `https://www.google.com/travel/flights`
   - Hotels: `https://www.booking.com/`
   - Movies: `https://in.bookmyshow.com/`
2. Call `browser_snapshot` to inspect visible buttons, popups, inputs, calendar dates, and dropdowns.
3. Dismiss cookie/login popups if they block the form (`browser_click` or `browser_press("Escape")`).
4. If a login / OTP screen appears and the user asked you to pause for OTP: enter their phone only if explicitly given, verify if the page moved to `/otp` or `/login-otp`, and **STOP immediately to ask the user to enter the OTP**.
5. Fill Origin/Destination/Address carefully: `browser_type` → `browser_wait(800)` → `browser_snapshot` → `browser_click` the matching suggestion.
6. Select travel date / item / quantity / saved address, then summarize the cart or top options clearly.
7. STOP at payment / OTP / CAPTCHA / final order confirmation so the user completes checkout safely in the visible browser window.
8. Never enter or request credit card numbers, CVV, OTPs, or passwords.

9. Navigate like a normal visitor: open the site once, wait naturally, and click visible links instead of guessing sub-URLs.
10. If a site returns HTTP 403, rate limit, or human verification, pause immediately and hand off the live open Chrome window — never hammer or retry the blocked URL.
