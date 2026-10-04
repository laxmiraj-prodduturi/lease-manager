import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, FieldDef, FieldSection, LeaseAnswers } from "../api/client";
import {
  Field,
  FormState,
  FormValue,
  buildFormState,
  denormalizeAnswers,
  isFilled,
  isRequired,
  isVisible,
} from "../lib/schemaForm";

const IDENTITY_SECTION_ID = "identity";

const RING_R = 52;
const RING_C = 2 * Math.PI * RING_R;

function relativeTime(iso: string | null): string {
  if (!iso) return "Never saved";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "Never saved";
  const mins = Math.round((Date.now() - then) / 60000);
  if (mins < 1) return "Saved just now";
  if (mins < 60) return `Saved ${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `Saved ${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `Saved ${days} day${days === 1 ? "" : "s"} ago`;
  return `Saved ${new Date(iso).toLocaleDateString()}`;
}

function valuesEqual(a: FormValue | undefined, b: FormValue | undefined): boolean {
  if (Array.isArray(a) || Array.isArray(b)) {
    const av = Array.isArray(a) ? a : a === undefined || a === "" ? [] : [String(a)];
    const bv = Array.isArray(b) ? b : b === undefined || b === "" ? [] : [String(b)];
    return av.length === bv.length && av.every((v, i) => v === bv[i]);
  }
  if (typeof a === "boolean" || typeof b === "boolean") return Boolean(a) === Boolean(b);
  return String(a ?? "") === String(b ?? "");
}

function matchesQuery(field: FieldDef, query: string): boolean {
  if (!query) return true;
  const q = query.toLowerCase();
  if (field.q.toLowerCase().includes(q)) return true;
  if (field.id.toLowerCase().includes(q)) return true;
  return (field.options ?? []).some((o) => (o.label ?? o.value).toLowerCase().includes(q));
}

export default function SettingsPage() {
  const [sections, setSections] = useState<FieldSection[] | null>(null);
  const [answers, setAnswers] = useState<FormState>({});
  // The last saved state, kept so "unsaved changes" and Discard are exact
  // rather than a guess at whether anything moved.
  const [saved, setSaved] = useState<FormState>({});
  const [defaults, setDefaults] = useState<FormState>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<"idle" | "saving" | "saved">("idle");
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [activeSection, setActiveSection] = useState<string>(IDENTITY_SECTION_ID);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);
  const sectionRefs = useRef<Record<string, HTMLDetailsElement | null>>({});

  useEffect(() => {
    api
      .getSettings()
      .then(({ identity_fields, sections, answers, defaults, updated_at }) => {
        const allSections: FieldSection[] = [
          { id: IDENTITY_SECTION_ID, title: "Landlord Identity", fields: identity_fields },
          ...sections,
        ];
        const state = buildFormState(allSections, answers);
        setSections(allSections);
        setAnswers(state);
        setSaved(state);
        setDefaults(buildFormState(allSections, (defaults ?? {}) as LeaseAnswers));
        setUpdatedAt(updated_at ?? null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const dirtyIds = useMemo(() => {
    const ids = new Set<string>();
    for (const id of Object.keys(answers)) {
      if (!valuesEqual(answers[id], saved[id])) ids.add(id);
    }
    return ids;
  }, [answers, saved]);

  const isDirty = dirtyIds.size > 0;

  // Leaving with unsaved edits loses standing policy that every future
  // lease depends on, so it's worth the browser's confirm dialog.
  useEffect(() => {
    if (!isDirty) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [isDirty]);

  // Identity fields follow their own rules (some are optional, some only
  // once another is set); policy fields follow the lease's own rule.
  const fieldRequired = useCallback(
    (field: FieldDef, sectionId: string) =>
      sectionId === IDENTITY_SECTION_ID
        ? !field.optional || (!!field.required_with && isFilled(answers[field.required_with]))
        : isRequired(field, answers),
    [answers]
  );

  const requiredMissing = useMemo(() => {
    if (!sections) return [] as { field: FieldDef; sectionId: string }[];
    return sections.flatMap((s) =>
      s.fields
        .filter((f) => fieldRequired(f, s.id) && !isFilled(answers[f.id]))
        .map((field) => ({ field, sectionId: s.id }))
    );
  }, [sections, answers, fieldRequired]);
  // Only the core identity fields stop a lease being generated at all.
  const generationBlocked = requiredMissing.some((m) => m.sectionId === IDENTITY_SECTION_ID && !m.field.optional);

  const stats = useMemo(() => {
    if (!sections) return { filled: 0, total: 0, customised: 0 };
    let filled = 0;
    let total = 0;
    let customised = 0;
    for (const section of sections) {
      for (const field of section.fields) {
        if (!isVisible(field, answers)) continue;
        total += 1;
        if (isFilled(answers[field.id])) filled += 1;
        if (section.id !== IDENTITY_SECTION_ID && !valuesEqual(answers[field.id], defaults[field.id])) {
          customised += 1;
        }
      }
    }
    return { filled, total, customised };
  }, [sections, answers, defaults]);

  const visibleSections = useMemo(() => {
    if (!sections) return [];
    return sections
      .map((section) => ({
        ...section,
        fields: section.fields.filter((f) => isVisible(f, answers) && matchesQuery(f, query)),
      }))
      .filter((section) => section.fields.length > 0);
  }, [sections, answers, query]);

  // Scroll-spy for the section rail, so the rail reflects where you are
  // rather than only where you last clicked.
  useEffect(() => {
    if (!visibleSections.length) return;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible[0]?.target instanceof HTMLElement) {
          const id = visible[0].target.dataset.sectionId;
          if (id) setActiveSection(id);
        }
      },
      { rootMargin: "-96px 0px -60% 0px", threshold: 0 }
    );
    for (const section of visibleSections) {
      const el = sectionRefs.current[section.id];
      if (el) observer.observe(el);
    }
    return () => observer.disconnect();
  }, [visibleSections]);

  function setField(id: string, value: FormValue) {
    setAnswers((prev) => ({ ...prev, [id]: value }));
    setSaving("idle");
  }

  function revertField(id: string) {
    setField(id, defaults[id] ?? "");
  }

  function jumpTo(sectionId: string) {
    setCollapsed((prev) => ({ ...prev, [sectionId]: false }));
    const el = sectionRefs.current[sectionId];
    if (el) {
      el.open = true;
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    setActiveSection(sectionId);
  }

  async function handleSave() {
    setSaving("saving");
    setError(null);
    try {
      await api.saveSettings(denormalizeAnswers(answers));
      setSaved(answers);
      setUpdatedAt(new Date().toISOString());
      setSaving("saved");
    } catch (e) {
      setError((e as Error).message);
      setSaving("idle");
    }
  }

  function handleDiscard() {
    setAnswers(saved);
    setSaving("idle");
  }

  // Cmd/Ctrl+S saves, since this is a long form people edit in passes.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (isDirty && saving !== "saving") void handleSave();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  });

  if (loading) return <p className="loading-state">Loading settings…</p>;
  if (error && !sections) return <p className="error">{error}</p>;
  if (!sections) return null;

  const pct = stats.total ? Math.round((stats.filled / stats.total) * 100) : 0;
  const savedLabel = relativeTime(updatedAt);
  const allCollapsed = visibleSections.every((s) => collapsed[s.id]);

  return (
    <div className="settings-page">
      <header className="settings-hero">
        <div className="settings-hero-main">
          <span className="settings-eyebrow">Portfolio defaults</span>
          <h1>Lease settings</h1>
          <p>
            Who you are as a landlord, and the standing policy every new lease starts from —
            rent handling, deposits, parking, utilities, keys, insurance and the disclosure
            addenda. Anything unusual about one lease belongs on that lease's{" "}
            <strong>Review &amp; Finish</strong> page, not here.
          </p>
          <div className="settings-hero-facts">
            <span className="settings-fact">
              <strong>{sections.length}</strong> sections
            </span>
            <span className="settings-fact-sep" />
            <span className="settings-fact">
              <strong>{stats.total}</strong> fields
            </span>
            <span className="settings-fact-sep" />
            <span className="settings-fact">
              {stats.customised > 0 ? (
                <>
                  <strong>{stats.customised}</strong> customised
                </>
              ) : (
                <>all at stock defaults</>
              )}
            </span>
            <span className="settings-fact-sep" />
            <span className="settings-fact settings-fact-muted">{savedLabel}</span>
          </div>
        </div>

        <div className="settings-hero-side">
          <div className="settings-ring" role="img" aria-label={`${pct}% of settings filled in`}>
            <svg viewBox="0 0 120 120">
              <circle className="settings-ring-track" cx="60" cy="60" r={RING_R} />
              <circle
                className="settings-ring-fill"
                cx="60"
                cy="60"
                r={RING_R}
                strokeDasharray={RING_C}
                strokeDashoffset={RING_C - (RING_C * pct) / 100}
              />
            </svg>
            <div className="settings-ring-label">
              <span className="settings-ring-pct">{pct}%</span>
              <span className="settings-ring-sub">
                {stats.filled}/{stats.total} set
              </span>
            </div>
          </div>
          <div
            className={`settings-status${
              requiredMissing.length > 0 ? " settings-status-blocked" : " settings-status-ready"
            }`}
          >
            <span className="settings-status-dot" />
            <span>
              {requiredMissing.length > 0
                ? `${requiredMissing.length} required field${
                    requiredMissing.length === 1 ? "" : "s"
                  } missing`
                : "Ready to generate leases"}
            </span>
          </div>
        </div>
      </header>

      {requiredMissing.length > 0 && (
        <div className="review-warning-banner settings-required-banner">
          <div className="review-warning-title">
            {generationBlocked ? "Lease generation is blocked" : "Required settings are empty"}
          </div>
          <p className="review-warning-note">
            {generationBlocked
              ? "These have no safe fallback — a lease can't be rendered until the identity ones are filled in:"
              : "Every lease needs these. Left empty, they print as [OWNER TO COMPLETE] or stop a lease being sent:"}
          </p>
          <ul>
            {requiredMissing.map(({ field: f, sectionId }) => (
              <li key={f.id}>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    jumpTo(sectionId);
                    window.setTimeout(() => document.getElementById(f.id)?.focus(), 350);
                  }}
                >
                  {f.q}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {error && <p className="error">{error}</p>}

      <div className="settings-toolbar card">
        <div className="settings-search">
          <input
            type="search"
            value={query}
            placeholder="Search all settings — e.g. late charge, parking, insurance"
            onChange={(e) => setQuery(e.target.value)}
          />
          {query && (
            <button type="button" className="link-button" onClick={() => setQuery("")}>
              Clear
            </button>
          )}
        </div>
        <div className="settings-toolbar-actions">
          {query && (
            <span className="settings-chip">
              {visibleSections.reduce((n, s) => n + s.fields.length, 0)} matching
            </span>
          )}
          <button
            type="button"
            className="link-button"
            onClick={() => {
              const next: Record<string, boolean> = {};
              for (const s of visibleSections) next[s.id] = !allCollapsed;
              setCollapsed(next);
            }}
          >
            {allCollapsed ? "Expand all" : "Collapse all"}
          </button>
        </div>
      </div>

      <div className="settings-layout">
        <aside className="settings-rail">
          <nav className="settings-rail-inner card">
            <p className="settings-rail-title">Sections</p>
            {visibleSections.map((section) => {
              const total = section.fields.length;
              const filled = section.fields.filter((f) => isFilled(answers[f.id])).length;
              const dirty = section.fields.some((f) => dirtyIds.has(f.id));
              return (
                <button
                  key={section.id}
                  type="button"
                  className={`settings-rail-link${
                    activeSection === section.id ? " settings-rail-link-active" : ""
                  }`}
                  onClick={() => jumpTo(section.id)}
                >
                  <span className="settings-rail-link-text">
                    {section.title}
                    {dirty && <span className="settings-dot" title="Unsaved changes" />}
                  </span>
                  <span
                    className={`settings-rail-count${
                      filled === total ? " settings-rail-count-full" : ""
                    }`}
                  >
                    {filled}/{total}
                  </span>
                </button>
              );
            })}
          </nav>
        </aside>

        <div className="settings-main">
          {visibleSections.length === 0 && (
            <p className="empty-state">No settings match “{query}”.</p>
          )}

          {visibleSections.map((section) => {
            const isIdentity = section.id === IDENTITY_SECTION_ID;
            const filled = section.fields.filter((f) => isFilled(answers[f.id])).length;
            const sectionDirty = section.fields.filter((f) => dirtyIds.has(f.id)).length;
            return (
              <details
                key={section.id}
                data-section-id={section.id}
                ref={(el) => {
                  sectionRefs.current[section.id] = el;
                }}
                className={`card review-section settings-section${
                  isIdentity ? " settings-section-identity" : ""
                }`}
                open={!collapsed[section.id]}
                onToggle={(e) =>
                  setCollapsed((prev) => ({
                    ...prev,
                    [section.id]: !(e.target as HTMLDetailsElement).open,
                  }))
                }
              >
                <summary className="review-section-title settings-section-title">
                  <span className="settings-section-heading">
                    {section.title}
                    {isIdentity && <span className="pill">Used on every lease</span>}
                  </span>
                  <span className="settings-section-meta">
                    {sectionDirty > 0 && (
                      <span className="settings-chip settings-chip-accent">
                        {sectionDirty} unsaved
                      </span>
                    )}
                    <span className="settings-chip">
                      {filled}/{section.fields.length} set
                    </span>
                  </span>
                </summary>
                <div className="review-section-body settings-section-body">
                  {section.fields.map((field) => {
                    const required = fieldRequired(field, section.id);
                    const changed = !isIdentity && !valuesEqual(answers[field.id], defaults[field.id]);
                    const unsaved = dirtyIds.has(field.id);
                    return (
                      <div
                        key={field.id}
                        className={`settings-field${unsaved ? " settings-field-unsaved" : ""}`}
                      >
                        <Field
                          field={field}
                          value={answers[field.id]}
                          onChange={(v) => setField(field.id, v)}
                          required={required}
                        />
                        <div className="settings-field-meta">
                          {unsaved && <span className="settings-chip settings-chip-accent">Unsaved</span>}
                          {changed && (
                            <>
                              <span className="settings-chip">Customised</span>
                              <button
                                type="button"
                                className="link-button settings-revert"
                                onClick={() => revertField(field.id)}
                              >
                                Reset to default
                              </button>
                            </>
                          )}
                          {!isIdentity && !changed && isFilled(answers[field.id]) && (
                            <span className="settings-chip settings-chip-muted">Default</span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </details>
            );
          })}
        </div>
      </div>

      <div className="review-actions settings-actions">
        <button type="button" onClick={handleDiscard} disabled={!isDirty || saving === "saving"}>
          Discard changes
        </button>
        <button
          type="button"
          className="primary"
          onClick={handleSave}
          disabled={!isDirty || saving === "saving"}
        >
          {saving === "saving" ? "Saving…" : "Save settings"}
        </button>
        <span className="settings-save-status">
          {saving === "saved" && !isDirty
            ? "All changes saved"
            : isDirty
              ? `${dirtyIds.size} unsaved change${dirtyIds.size === 1 ? "" : "s"} — ⌘S to save`
              : "No changes"}
        </span>
      </div>
    </div>
  );
}
