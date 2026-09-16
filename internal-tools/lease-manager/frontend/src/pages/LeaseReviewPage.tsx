import { useEffect, useMemo, useState } from "react";
import { api, FieldDef, FieldSchema } from "../api/client";
import { AlertIcon, ChevronLeftIcon } from "../components/icons";
import { Field, FormState, buildFormState, denormalizeAnswers, isVisible } from "../lib/schemaForm";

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
  const [blockingIssues, setBlockingIssues] = useState<string[]>([]);

  function loadReview() {
    return api.getLeaseReview(leaseId).then(({ schema, answers, blocking_issues }) => {
      setSchema(schema);
      setAnswers(buildFormState(schema.sections, answers));
      setBlockingIssues(blocking_issues);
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
    const { blocking_issues } = await api.getLeaseReview(leaseId);
    setBlockingIssues(blocking_issues);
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

  if (loading) return <p className="loading-state">Loading lease review…</p>;
  if (error) return <p className="error">{error}</p>;
  if (!schema) return null;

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
            Every field below is editable for this lease specifically. Anything you leave blank
            prints as a plain blank line in the final PDF — nothing is guessed for you.
          </p>
        </div>
      </div>

      {blockingIssues.length > 0 && (
        <div className="review-warning-banner">
          <div className="review-warning-title">
            <AlertIcon />
            Not ready to sign — unresolved items
          </div>
          <ul>
            {blockingIssues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
          <p className="review-warning-note">
            The downloaded PDF will show this same warning on its first page until these are
            resolved.
          </p>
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
          Save &amp; download final draft
        </button>
      </div>
    </div>
  );
}
