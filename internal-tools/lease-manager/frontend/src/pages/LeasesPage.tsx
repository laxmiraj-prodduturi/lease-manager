import { ChangeEvent, useEffect, useState } from "react";
import { api, Lease } from "../api/client";

export default function LeasesPage() {
  const [leases, setLeases] = useState<Lease[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [uploadingId, setUploadingId] = useState<string | null>(null);

  function refresh() {
    api.getLeases().then(setLeases).catch((e) => setError(e.message));
  }

  useEffect(refresh, []);

  async function handleUpload(leaseId: string, e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingId(leaseId);
    setError(null);
    try {
      await api.uploadSignedLease(leaseId, file);
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploadingId(null);
      e.target.value = "";
    }
  }

  return (
    <div>
      <h1>Leases</h1>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Lease</th>
            <th>Property</th>
            <th>Generated</th>
            <th>Status</th>
            <th>Draft</th>
            <th>Signed Copy</th>
          </tr>
        </thead>
        <tbody>
          {leases.map((l) => (
            <tr key={l.lease_id}>
              <td>{l.lease_id}</td>
              <td>{l.property_id}</td>
              <td>{l.generated_date}</td>
              <td>
                <span className="status-badge">{l.status}</span>
              </td>
              <td>
                <a href={api.draftDownloadUrl(l.lease_id)}>download</a>
              </td>
              <td>
                {l.status === "signed" ? (
                  "uploaded"
                ) : (
                  <input
                    type="file"
                    accept="application/pdf"
                    disabled={uploadingId === l.lease_id}
                    onChange={(e) => handleUpload(l.lease_id, e)}
                  />
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
