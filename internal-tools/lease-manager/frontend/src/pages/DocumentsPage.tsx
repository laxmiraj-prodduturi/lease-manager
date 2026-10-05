import { useEffect, useMemo, useState } from "react";
import { Property, StoredDocument, api } from "../api/client";
import DocumentList, { DOCUMENT_TYPE_LABEL, UNASSIGNED } from "../components/DocumentList";
import { PageSkeleton } from "../components/ui";

// Every filed document across the portfolio - including ones filed without
// a property ("unassigned"), which no property page would show.
export default function DocumentsPage() {
  const [documents, setDocuments] = useState<StoredDocument[]>([]);
  const [properties, setProperties] = useState<Property[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [propertyFilter, setPropertyFilter] = useState("all");
  const [typeFilter, setTypeFilter] = useState("all");

  useEffect(() => {
    Promise.all([api.listDocuments(), api.getProperties()])
      .then(([docs, props]) => {
        setDocuments(docs);
        setProperties(props);
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, []);

  const types = useMemo(() => Array.from(new Set(documents.map((d) => d.document_type))), [documents]);
  const hasUnassigned = documents.some((d) => d.property_id === UNASSIGNED);
  const shown = documents.filter(
    (d) =>
      (propertyFilter === "all" || d.property_id === propertyFilter) &&
      (typeFilter === "all" || d.document_type === typeFilter)
  );

  if (loading) return <PageSkeleton cards={2} />;
  if (error) return <p className="error">{error}</p>;

  return (
    <div className="page-enter">
      <div className="page-header">
        <h1>Documents</h1>
        <p>
          Everything filed for your properties — insurance, signed leases, receipts, inspections and notices. Attach
          files in the chat and the assistant files them here.
        </p>
      </div>

      {documents.length > 0 && (
        <div className="document-filters">
          <label>
            Property
            <select value={propertyFilter} onChange={(e) => setPropertyFilter(e.target.value)}>
              <option value="all">All properties</option>
              {properties.map((p) => (
                <option key={p.property_id} value={p.property_id}>
                  {p.street || p.address}
                </option>
              ))}
              {hasUnassigned && <option value={UNASSIGNED}>Unassigned</option>}
            </select>
          </label>
          <label>
            Type
            <select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
              <option value="all">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {DOCUMENT_TYPE_LABEL[t] ?? t}
                </option>
              ))}
            </select>
          </label>
          <span className="document-count">
            {shown.length} of {documents.length}
          </span>
        </div>
      )}

      <DocumentList
        documents={shown}
        properties={properties}
        emptyMessage={documents.length ? "No documents match these filters." : undefined}
      />
    </div>
  );
}
