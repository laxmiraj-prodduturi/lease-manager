// Thin wrapper around the Places API (New) JS surface
// (google.maps.places.AutocompleteSuggestion / Place), verified against
// this project's actual API key - the classic Autocomplete widget and the
// legacy REST endpoints are NOT enabled on this key's project, only the
// new Places API, so this deliberately does not use
// google.maps.places.Autocomplete or the pre-built PlaceAutocompleteElement
// (whose shadow-DOM UI can't be styled to match this app anyway) - instead
// it calls the underlying suggestion/details methods directly and renders
// a plain styled dropdown.

export interface AddressSuggestion {
  placeId: string;
  text: string;
}

export interface AddressComponents {
  street: string;
  city: string;
  state: string;
  postalCode: string;
}

let scriptPromise: Promise<void> | null = null;

export function loadGoogleMapsScript(): Promise<void> {
  const apiKey = import.meta.env.VITE_GOOGLE_PLACES_API_KEY;
  if (!apiKey) return Promise.reject(new Error("VITE_GOOGLE_PLACES_API_KEY is not set"));

  if (!scriptPromise) {
    scriptPromise = new Promise((resolve, reject) => {
      const w = window as unknown as { google?: unknown };
      if (w.google) return resolve();
      const script = document.createElement("script");
      script.src = `https://maps.googleapis.com/maps/api/js?key=${apiKey}&libraries=places&v=weekly&loading=async`;
      script.async = true;
      script.onload = () => resolve();
      script.onerror = () => reject(new Error("Failed to load Google Maps script"));
      document.head.appendChild(script);
    });
  }
  return scriptPromise;
}

// A single autocomplete "session" groups a user's search + selection into
// one billable session per Google's pricing model, instead of one billed
// lookup per keystroke - reset after each completed selection.
let sessionToken: google.maps.places.AutocompleteSessionToken | null = null;

function getSessionToken(): google.maps.places.AutocompleteSessionToken {
  const { AutocompleteSessionToken } = google.maps.places;
  if (!sessionToken) sessionToken = new AutocompleteSessionToken();
  return sessionToken;
}

export function resetAddressSession(): void {
  sessionToken = null;
}

export async function fetchAddressSuggestions(input: string): Promise<AddressSuggestion[]> {
  if (!input.trim()) return [];
  const { AutocompleteSuggestion } = await google.maps.importLibrary("places") as google.maps.PlacesLibrary;
  const { suggestions } = await AutocompleteSuggestion.fetchAutocompleteSuggestions({
    input,
    includedPrimaryTypes: ["street_address", "premise", "subpremise"],
    sessionToken: getSessionToken(),
  });
  return suggestions
    .filter((s) => s.placePrediction)
    .map((s) => ({ placeId: s.placePrediction!.placeId, text: s.placePrediction!.text.text }));
}

function findComponent(
  components: google.maps.places.AddressComponent[],
  ...types: string[]
): string {
  for (const type of types) {
    const match = components.find((c) => c.types.includes(type));
    if (match) return type === "administrative_area_level_1" ? match.shortText ?? "" : match.longText ?? "";
  }
  return "";
}

export async function fetchAddressComponents(placeId: string): Promise<AddressComponents> {
  const { Place } = await google.maps.importLibrary("places") as google.maps.PlacesLibrary;
  const place = new Place({ id: placeId });
  await place.fetchFields({ fields: ["addressComponents"] });
  const components = place.addressComponents ?? [];
  resetAddressSession();
  return {
    street: [findComponent(components, "street_number"), findComponent(components, "route")]
      .filter(Boolean)
      .join(" "),
    city: findComponent(components, "locality", "sublocality", "postal_town"),
    state: findComponent(components, "administrative_area_level_1"),
    postalCode: findComponent(components, "postal_code"),
  };
}
