import { useEffect, useMemo, useState } from "react";
import { api, FieldDef, FieldSchema, LeaseIssue } from "../api/client";
import { AlertIcon, ChevronLeftIcon } from "../components/icons";
import { Field, FormState, buildFormState, denormalizeAnswers, isFilled, isRequired, isVisible } from "../lib/schemaForm";

interface Props {
  leaseId: string;
  onDone: () => void;
}

export default function LeaseReviewPage({ leaseId, onDone }: Props) {
  const [schema, setSchema] = useState<FieldSchema | null>(null);
  const [answers, setAnswers] = useState<FormState>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<"idle" | "saving" | "saved">("idle");
  const [issues, setIssues] = useState<LeaseIssue[]>([]);
  const [status, setStatus] = useState<string>("draft");
  const [marking, setMarking] = useState(false);

  function loadReview() {
    return api.getLeaseReview(leaseId).then(({ schema, answers, issues, status }) => {
      setSchema(schema);
      setAnswers(buildFormState(schema.sections, answers));
      setIssues(issues);
      setStatus(status);
    });
  }

  useEffect(() => {
    loadReview()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [leaseId]);

  const fieldById = useMemo(() => {
    const map = new Map<string, FieldDef>();
    schema?.sections.forEach((s) => s.fields.forEach((f) => map.set(f.id, f)));
    return map;
  }, [schema]);

  function setField(id: string, value: FormState[string]) {
    setAnswers((prev) => ({ ...prev, [id]: value }));
    setSaving("idle");
  }

  async function saveAnswers() {
    setSaving("saving");
    const payload = denormalizeAnswers(answers);
    await api.saveLeaseAnswers(leaseId, payload);
    const refreshed = await api.getLeaseReview(leaseId);
    setIssues(refreshed.issues);
    setStatus(refreshed.status);
    setSaving("saved");
    return payload;
  }

  async function handleSaveOnly() {
    try {
      await saveAnswers();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function handleSaveAndDownload() {
    try {
      await saveAnswers();
      window.location.href = api.draftDownloadUrl(leaseId);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function handleMarkReady() {
    setMarking(true);
    setError(null);
    try {
      await saveAnswers();
      const lease = await api.markLeaseReady(leaseId);
      setStatus(lease.status);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setMarking(false);
    }
  }

  if (loading) return <p className="loading-state">Loading lease review…</p>;
  if (error) return <p className="error">{error}</p>;
  if (!schema) return null;

  const blocking = issues.filter((i) => i.level === "blocking");
  const requiredEmpty = schema.sections.flatMap((s) =>
    s.fields.filter((f) => isRequired(f, answers) && !isFilled(answers[f.id]))
  );
  const warnings = issues.filter((i) => i.level === "warning");

  return (
    <div>
      <div className="page-header">
        <div className="review-header-row">
          <button type="button" className="link-button" onClick={onDone}>
            <ChevronLeftIcon />
            Back
          </button>
        </div>
        <div>
          <h1>Review &amp; Finish Lease</h1>
          <p>
            Every field below is editable for this lease specifically. Fields marked{" "}
            <span className="form-field-required">*</span> are required: left blank, they print as
            [OWNER TO COMPLETE]. Any other blank prints as a plain blank line — nothing is guessed for you.
          </p>
        </div>
      </div>

      {blocking.length > 0 && (
        <div className="review-warning-banner">
          <div className="review-warning-title">
            <AlertIcon />
            Not ready to sign — {blocking.length} item{blocking.length === 1 ? "" : "s"} must be fixed
          </div>
          <ul>
            {blocking.map((issue) => (
              <li key={issue.message}>{issue.message}</li>
            ))}
          </ul>
          <p className="review-warning-note">
            The downloaded PDF shows this same warning on its first page until these are resolved.
          </p>
        </div>
      )}

      {requiredEmpty.length > 0 && (
        <div className="review-warning-banner review-warning-banner-soft">
          <div className="review-warning-title">
            <AlertIcon />
            {requiredEmpty.length} required field{requiredEmpty.length === 1 ? " is" : "s are"} empty
          </div>
          <ul>
            {requiredEmpty.map((f) => (
              <li key={f.id}>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => document.getElementById(f.id)?.focus()}
                >
                  {f.q}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="review-warning-banner review-warning-banner-soft">
          <div className="review-warning-title">
            <AlertIcon />
            Worth checking before signing
          </div>
          <ul>
            {warnings.map((issue) => (
              <li key={issue.message}>{issue.message}</li>
            ))}
          </ul>
          <p className="review-warning-note">
            These don't block signing — they may well be right for this deal — but a person
            should confirm them rather than the app assuming.
          </p>
        </div>
      )}

      {status !== "draft" && (
        <div className="review-ready-banner">
          This lease is marked <strong>{status}</strong>.
        </div>
      )}

      {schema.sections.map((section) => {
        const visibleFields = section.fields.filter(
          (f) => fieldById.has(f.id) && isVisible(f, answers)
        );
        if (visibleFields.length === 0) return null;
        return (
          <details key={section.id} className="card review-section" open>
            <summary className="review-section-title">{section.title}</summary>
            <div className="review-section-body">
              {visibleFields.map((field) => (
                <Field
                  key={field.id}
                  field={field}
                  value={answers[field.id]}
                  onChange={(v) => setField(field.id, v)}
                  required={isRequired(field, answers)}
                />
              ))}
            </div>
          </details>
        );
      })}

      <div className="review-actions">
        <button type="button" onClick={handleSaveOnly} disabled={saving === "saving"}>
          {saving === "saved" ? "Saved" : "Save progress"}
        </button>
        <button type="button" className="primary" onClick={handleSaveAndDownload}>
          Save &amp; download draft
        </button>
        <button
          type="button"
          onClick={handleMarkReady}
          disabled={marking || blocking.length > 0 || status !== "draft"}
          title={
            blocking.length > 0
              ? "Fix the blocking items above first"
              : status !== "draft"
                ? `Already marked ${status}`
                : "Mark this lease ready for signature"
          }
        >
          {marking ? "Checking…" : status !== "draft" ? "Marked ready" : "Mark ready to sign"}
        </button>
      </div>
    </div>
  );
}
