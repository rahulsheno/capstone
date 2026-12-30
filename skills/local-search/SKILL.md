---
name: local-search
description: Find nearby places, stores, restaurants, hospitals, or services with real addresses, distances, and Google Maps links.
---
# Local Search Workflow

1. Call `get_location` first to determine the user's current city, neighborhood, and coordinates.
2. Call `search_places(query, lat, lon)` (uses OpenStreetMap Nominatim — fast, zero CAPTCHA, returns real addresses, straight-line km distances, and Google Maps links).
3. Include the city name in `query` when coordinates are unavailable (e.g., `KFC Bengaluru`).
4. Present the top 3-5 verified places clearly with name, distance, address, and map link.
5. Never invent phone numbers, ratings, or distances not present in tool output.
