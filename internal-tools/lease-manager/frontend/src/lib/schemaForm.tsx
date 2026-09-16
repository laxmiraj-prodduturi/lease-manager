import { FieldDef, FieldSection, LeaseAnswers } from "../api/client";

// Internal form representation keeps every "choice" field as a string[]
// (even single-select ones) since the underlying document can legitimately
// have more than one box checked (e.g. rent payment method), and collapses
// back down to a plain string/array/omitted key on save - matching what
// the backend pipeline already accepts. Shared by the lease review form and
// the Settings (standard template) form, which are both driven off the
// same field_schema.json shape.
export type FormValue = string | boolean | string[];
export type FormState = Record<string, FormValue>;

export function normalizeForForm(field: FieldDef, raw: unknown): FormValue {
  if (field.type === "checkbox") return raw === true || raw === "yes" || raw === "true";
  if (field.type === "choice") {
    if (Array.isArray(raw)) return raw.map(String);
    if (raw === null || raw === undefined || raw === "") return [];
    return [String(raw)];
  }
  return raw === null || raw === undefined ? "" : String(raw);
}

export function denormalizeForSave(value: FormValue): unknown {
  if (Array.isArray(value)) {
    if (value.length === 0) return "";
    if (value.length === 1) return value[0];
    return value;
  }
  return value;
}

export function isVisible(field: FieldDef, answers: FormState): boolean {
  if (!field.dependsOn) return true;
  return Object.entries(field.dependsOn).every(([depId, expected]) => {
    const current = answers[depId];
    if (Array.isArray(current)) return current.includes(String(expected));
    if (typeof current === "boolean") return current === expected;
    return String(current ?? "") === String(expected);
  });
}

export function buildFormState(sections: FieldSection[], answers: LeaseAnswers): FormState {
  const state: FormState = {};
  for (const section of sections) {
    for (const field of section.fields) {
      state[field.id] = normalizeForForm(field, answers[field.id]);
    }
  }
  return state;
}

export function denormalizeAnswers(state: FormState): LeaseAnswers {
  const payload: LeaseAnswers = {};
  for (const [id, value] of Object.entries(state)) {
    payload[id] = denormalizeForSave(value);
  }
  return payload;
}

export function Field({
  field,
  value,
  onChange,
  required = false,
}: {
  field: FieldDef;
  value: FormValue;
  onChange: (v: FormValue) => void;
  // True only for fields with no safe fallback if left blank (e.g.
  // Settings' landlord-identity fields) - unlike every other field here,
  // leaving one of these blank doesn't just print a blank line, it blocks
  // lease generation entirely (a 422). Changes the label and placeholder
  // so that distinction is visible instead of looking like any other
  // optional field.
  required?: boolean;
}) {
  if (field.type === "checkbox") {
    return (
      <label className="form-checkbox-row">
        <input
          type="checkbox"
          checked={value === true}
          onChange={(e) => onChange(e.target.checked)}
        />
        {field.q}
      </label>
    );
  }

  if (field.type === "choice") {
    const selected = Array.isArray(value) ? value : [];
    return (
      <div className="form-field">
        <label>{field.q}</label>
        <div className="form-choice-group">
          {(field.options ?? []).map((opt) => (
            <label key={opt.value} className="form-checkbox-row form-choice-option">
              <input
                type="checkbox"
                checked={selected.includes(opt.value)}
                onChange={(e) => {
                  const next = e.target.checked
                    ? [...selected, opt.value]
                    : selected.filter((v) => v !== opt.value);
                  onChange(next);
                }}
              />
              {opt.label ?? opt.value}
            </label>
          ))}
        </div>
      </div>
    );
  }

  const placeholder = required
    ? "Required — used on every lease you generate"
    : field.default
      ? `default: ${field.default}`
      : "leave blank to print as a blank line";

  return (
    <div className="form-field">
      <label htmlFor={field.id}>
        {field.q}
        {required && <span className="form-field-required">*</span>}
      </label>
      <input
        id={field.id}
        type="text"
        value={typeof value === "string" ? value : ""}
        placeholder={placeholder}
        className={required && !value ? "form-field-missing" : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}
