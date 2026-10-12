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

export function isFilled(value: FormValue | undefined): boolean {
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "boolean") return true;
  return String(value ?? "").trim() !== "";
}

// Whether a lease needs this field answered: the same rule the PDF uses to
// print "[OWNER TO COMPLETE]" for a blank (backend lease_pdf
// _blank_needs_flag) - not marked optional, no stated default, and in
// effect given the other answers. A checkbox is never "missing": unticked
// is an answer.
export function isRequired(field: FieldDef, answers: FormState): boolean {
  if (field.optional || field.default !== undefined || field.type === "checkbox") return false;
  return isVisible(field, answers);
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
  // A field the lease needs answered (see isRequired, or Settings' identity
  // rules). Marked with a red asterisk, and outlined while still empty.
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
        <label>
          {field.q}
          {required && <RequiredMark />}
        </label>
        <div className={`form-choice-group${required && selected.length === 0 ? " form-choice-missing" : ""}`}>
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

  if (field.computed) {
    return (
      <div className="form-field">
        <label htmlFor={field.id}>{field.q}</label>
        <input
          id={field.id}
          type="text"
          value={typeof value === "string" ? `$${value}` : ""}
          readOnly
          tabIndex={-1}
          className="form-field-computed"
        />
      </div>
    );
  }

  const placeholder = required
    ? "Required"
    : field.default
      ? `default: ${field.default}`
      : "leave blank to print as a blank line";

  return (
    <div className="form-field">
      <label htmlFor={field.id}>
        {field.q}
        {required && <RequiredMark />}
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

function RequiredMark() {
  return (
    <span className="form-field-required" title="Required" aria-label="required">
      *
    </span>
  );
}
