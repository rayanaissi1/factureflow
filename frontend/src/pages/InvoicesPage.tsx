import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type DragEvent, useDeferredValue, useRef, useState } from "react";
import { Link } from "react-router";

import { api, PAGE_SIZE } from "../api/client";
import type { InvoiceStatus, InvoiceSummary } from "../api/types";
import { Badge, ErrorNote } from "../components/ui";
import { formatAmount, formatDate } from "../lib/format";
import { ACTION, STATUS } from "../lib/labels";

const FILTERS: (InvoiceStatus | null)[] = [
  null,
  "AWAITING_REVIEW",
  "FAILED",
  "CORRECTION_REQUESTED",
  "APPROVED",
  "REJECTED",
];
const POLL_MS = 2500;

export const isBusy = (status: InvoiceStatus) => status === "RECEIVED" || status === "PROCESSING";

export function InvoicesPage() {
  const [status, setStatus] = useState<InvoiceStatus | null>(null);
  const [text, setText] = useState("");
  const [offset, setOffset] = useState(0);
  const search = useDeferredValue(text.trim());
  const { data, error, isPending } = useQuery({
    queryKey: ["invoices", { status, search, offset }],
    queryFn: () => api.invoices({ status, text: search, offset }),
    placeholderData: keepPreviousData,
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => isBusy(item.status)) ? POLL_MS : false,
  });

  return (
    <div className="page">
      <Uploader />
      <div className="filters">
        <div role="group" aria-label="Filtrer par état">
          {FILTERS.map((filter) => (
            <button
              key={filter ?? "all"}
              type="button"
              aria-pressed={status === filter}
              onClick={() => {
                setStatus(filter);
                setOffset(0);
              }}
            >
              {filter ? STATUS[filter].label : "Toutes"}
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label="Rechercher une facture"
          placeholder="Numéro, fournisseur, commande"
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            setOffset(0);
          }}
        />
      </div>
      <ErrorNote error={error} />
      {isPending && !error && <p className="empty">Chargement des factures…</p>}
      {data && data.items.length === 0 && (
        <p className="empty">
          {status || search
            ? "Aucune facture ne correspond à ce filtre."
            : "Déposez une première facture pour lancer son contrôle."}
        </p>
      )}
      {data && data.items.length > 0 && <InvoiceTable items={data.items} />}
      {data && data.total > PAGE_SIZE && (
        <Pager offset={offset} total={data.total} onChange={setOffset} />
      )}
    </div>
  );
}

function InvoiceTable({ items }: { items: InvoiceSummary[] }) {
  return (
    <div className="scroll">
      <table className="invoices">
        <thead>
          <tr>
            <th>Facture</th>
            <th>Fournisseur</th>
            <th>Date</th>
            <th className="number">Total TTC</th>
            <th>État</th>
            <th>Recommandation</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              <td>
                <Link to={`/factures/${item.id}`}>{item.invoice_number ?? item.filename}</Link>
              </td>
              <td dir="auto">{item.supplier_name ?? "–"}</td>
              <td>{formatDate(item.issue_date)}</td>
              <td className="number">{formatAmount(item.total)}</td>
              <td>
                <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
              </td>
              <td>
                {item.recommended_action && ACTION[item.recommended_action].label}
                {item.anomaly_count > 0 && (
                  <small>
                    {item.anomaly_count} anomalie{item.anomaly_count > 1 && "s"}
                  </small>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Uploader() {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const results = await Promise.allSettled(files.map(api.upload));
      const failures = results.flatMap((result, index) =>
        result.status === "rejected"
          ? [`${files[index]?.name} : ${(result.reason as Error).message}`]
          : [],
      );
      if (failures.length > 0) throw new Error(failures.join("\n"));
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["invoices"] }),
  });

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    upload.mutate([...event.dataTransfer.files]);
  }

  return (
    <div>
      <div
        className={dragging ? "uploader dragging" : "uploader"}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
      >
        <button
          type="button"
          className="primary"
          disabled={upload.isPending}
          onClick={() => input.current?.click()}
        >
          {upload.isPending ? "Envoi en cours…" : "Ajouter des factures"}
        </button>
        <span className="muted">ou déposez-les ici : PDF, PNG ou JPEG, 10 Mo au plus</span>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept="application/pdf,image/png,image/jpeg"
          onChange={(event) => {
            upload.mutate([...(event.target.files ?? [])]);
            event.target.value = "";
          }}
        />
      </div>
      <ErrorNote error={upload.error} />
    </div>
  );
}

function Pager(props: { offset: number; total: number; onChange: (offset: number) => void }) {
  const { offset, total, onChange } = props;
  const last = Math.min(offset + PAGE_SIZE, total);
  return (
    <div className="pager">
      <button type="button" disabled={offset === 0} onClick={() => onChange(offset - PAGE_SIZE)}>
        Précédentes
      </button>
      <span>
        {offset + 1} à {last} sur {total}
      </span>
      <button type="button" disabled={last >= total} onClick={() => onChange(offset + PAGE_SIZE)}>
        Suivantes
      </button>
    </div>
  );
}
