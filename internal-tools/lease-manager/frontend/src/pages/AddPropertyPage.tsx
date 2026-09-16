import { FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { ChevronLeftIcon } from "../components/icons";
import {
  AddressSuggestion,
  fetchAddressComponents,
  fetchAddressSuggestions,
  loadGoogleMapsScript,
} from "../lib/googleMaps";

interface Props {
  onAdded: () => void;
  onCancel: () => void;
}

type MapsStatus = "loading" | "ready" | "unavailable";

export default function AddPropertyPage({ onAdded, onCancel }: Props) {
  const [mapsStatus, setMapsStatus] = useState<MapsStatus>("loading");
  const [addressQuery, setAddressQuery] = useState("");
  const [suggestions, setSuggestions] = useState<AddressSuggestion[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const [street, setStreet] = useState("");
  const [city, setCity] = useState("");
  const [state, setState] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [unitCount, setUnitCount] = useState("1");
  const [county, setCounty] = useState("");
  const [hoaName, setHoaName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    loadGoogleMapsScript()
      .then(() => setMapsStatus("ready"))
      .catch(() => setMapsStatus("unavailable"));
  }, []);

  function handleAddressInput(value: string) {
    setAddressQuery(value);
    setShowSuggestions(true);
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(async () => {
      try {
        setSuggestions(await fetchAddressSuggestions(value));
      } catch {
        setSuggestions([]);
      }
    }, 250);
  }

  async function handleSelectSuggestion(s: AddressSuggestion) {
    setAddressQuery(s.text);
    setShowSuggestions(false);
    setSuggestions([]);
    try {
      const parsed = await fetchAddressComponents(s.placeId);
      setStreet(parsed.street);
      setCity(parsed.city);
      setState(parsed.state);
      setPostalCode(parsed.postalCode);
    } catch {
      setError("Couldn't look up that address's details — fill in the fields below manually.");
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await api.addProperty({
        street,
        city,
        state,
        postal_code: postalCode,
        unit_count: Number(unitCount) || 1,
        notes: "",
        county,
        hoa_name: hoaName,
        parking_arrangement: "",
        utilities_split: "",
        keys_issued: "",
        key_replacement_fee: "",
      });
      onAdded();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  const canSubmit = Boolean(street && city && state && postalCode);

  return (
    <div>
      <div className="page-header">
        <div className="review-header-row">
          <button type="button" className="link-button" onClick={onCancel}>
            <ChevronLeftIcon />
            Back
          </button>
        </div>
        <div>
          <h1>Add Property</h1>
          <p>
            Add a rental property to your portfolio. Rent isn't set here — it's added per
            tenant when you add them via chat.
          </p>
        </div>
      </div>

      <div className="card" style={{ padding: "1.5rem", maxWidth: 480 }}>
        {error && <p className="error">{error}</p>}
        <form onSubmit={handleSubmit}>
          <label className="address-search-label">
            Search address
            <input
              type="text"
              autoFocus
              placeholder={mapsStatus === "ready" ? "Start typing an address…" : "Address lookup unavailable"}
              value={addressQuery}
              onChange={(e) => handleAddressInput(e.target.value)}
              onFocus={() => setShowSuggestions(true)}
              onBlur={() => setTimeout(() => setShowSuggestions(false), 150)}
              disabled={mapsStatus !== "ready"}
            />
            {showSuggestions && suggestions.length > 0 && (
              <div className="address-suggestions">
                {suggestions.map((s) => (
                  <button
                    type="button"
                    key={s.placeId}
                    className="address-suggestion"
                    onMouseDown={() => handleSelectSuggestion(s)}
                  >
                    {s.text}
                  </button>
                ))}
              </div>
            )}
          </label>
          {mapsStatus === "unavailable" && (
            <p className="chat-hint">
              Address autocomplete is unavailable right now — enter the fields below manually.
            </p>
          )}
          {mapsStatus === "loading" && <p className="chat-hint">Loading address lookup…</p>}

          <label>
            Street
            <input type="text" required value={street} onChange={(e) => setStreet(e.target.value)} />
          </label>
          <label>
            City
            <input type="text" required value={city} onChange={(e) => setCity(e.target.value)} />
          </label>
          <label>
            State
            <input type="text" required value={state} onChange={(e) => setState(e.target.value)} />
          </label>
          <label>
            Postal code
            <input type="text" required value={postalCode} onChange={(e) => setPostalCode(e.target.value)} />
          </label>
          <label>
            Unit count
            <input
              type="number"
              min="1"
              step="1"
              value={unitCount}
              onChange={(e) => setUnitCount(e.target.value)}
            />
          </label>
          <label>
            County (optional)
            <input type="text" value={county} onChange={(e) => setCounty(e.target.value)} />
          </label>
          <label>
            HOA name (optional)
            <input type="text" value={hoaName} onChange={(e) => setHoaName(e.target.value)} />
          </label>
          <button type="submit" disabled={submitting || !canSubmit}>
            {submitting ? "Adding…" : "Add property"}
          </button>
        </form>
      </div>
    </div>
  );
}
