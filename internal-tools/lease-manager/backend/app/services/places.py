"""Server-side Google Places (New) address lookup - shared by the chat
agent's lookup_address tool and the one-time
scripts/backfill_property_addresses.py, so both use identical parsing
logic instead of two copies that can drift.

Deliberately targets the *new* Places API surface
(places.googleapis.com/v1) rather than the legacy Places API or the
Geocoding API - confirmed by live testing against this project's actual
GOOGLE_PLACES_API_KEY, which returned REQUEST_DENIED "legacy API not
enabled" for both of those.
"""
import asyncio
import json
import ssl
import urllib.error
import urllib.request

import certifi

from app.config import settings

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def _search_text(query: str) -> dict | None:
    """Returns the best-match place (with addressComponents) for a
    free-text query, or None if nothing matched or the request failed.
    """
    body = json.dumps({"textQuery": query}).encode()
    req = urllib.request.Request(
        SEARCH_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": settings.google_places_api_key,
            "X-Goog-FieldMask": "places.addressComponents,places.formattedAddress",
        },
    )
    try:
        with urllib.request.urlopen(req, context=_SSL_CONTEXT, timeout=10) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError:
        return None
    places = data.get("places") or []
    return places[0] if places else None


def _find_component(components: list[dict], *types: str) -> str:
    for t in types:
        for c in components:
            if t in c.get("types", []):
                return c.get("shortText") if t == "administrative_area_level_1" else c.get("longText", "")
    return ""


def parse_components(components: list[dict]) -> dict:
    street_number = _find_component(components, "street_number")
    route = _find_component(components, "route")
    return {
        "street": " ".join(p for p in [street_number, route] if p),
        "city": _find_component(components, "locality", "sublocality", "postal_town"),
        "state": _find_component(components, "administrative_area_level_1"),
        "postal_code": _find_component(components, "postal_code"),
    }


async def lookup_address(query: str) -> dict | None:
    """Validates and parses a free-text address, returning
    {street, city, state, postal_code, formatted_address} or None if no
    match was found. The actual HTTP call is sync (urllib); run off the
    event loop thread so one lookup doesn't block other owners' concurrent
    chat requests while Google responds.
    """
    if not settings.google_places_api_key:
        return None
    place = await asyncio.to_thread(_search_text, query)
    if place is None:
        return None
    parsed = parse_components(place.get("addressComponents", []))
    parsed["formatted_address"] = place.get("formattedAddress", "")
    return parsed
