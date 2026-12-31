import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { api } from "../api/client";
import type { InvoiceDetail, User } from "../api/types";
import { AgentTrace, AnomalyList, RecommendationBlock } from "../components/Analysis";
import { DecisionBar } from "../components/DecisionBar";
import { DocumentPreview } from "../components/DocumentPreview";
import { ExtractionPanel } from "../components/ExtractionPanel";
import { Badge, ErrorNote, Section } from "../components/ui";
import { formatAmount, formatDateTime } from "../lib/format";
import { EVENT, labelOf, STATUS } from "../lib/labels";
import { isBusy } from "./InvoicesPage";

const POLL_MS = 1500;

export function InvoicePage({ user }: { user: User }) {
  const { id = "" } = useParams();
  const { data: invoice, error } = useQuery({
    queryKey: ["invoice", id],
    queryFn: () => api.invoice(id),
    refetchInterval: (query) =>
      query.state.data && isBusy(query.state.data.status) ? POLL_MS : false,
  });

  if (error) return <ErrorNote error={error} />;
  if (!invoice) return <p className="empty">Chargement de la facture…</p>;

  const editable = invoice.status === "AWAITING_REVIEW" || invoice.status === "FAILED";
  return (
    <div className="review">
      <div className="document">
        <DocumentPreview id={invoice.id} filename={invoice.filename} />
      </div>
      <div className="panel">
        <InvoiceHeader invoice={invoice} />
        {isBusy(invoice.status) && (
          <p className="busy" role="status">
            Lecture et contrôles en cours. Cette page se met à jour toute seule.
          </p>
        )}
        {invoice.error && <FailureNote invoice={invoice} />}
        {invoice.recommendation && <RecommendationBlock value={invoice.recommendation} />}
        <AnomalyList invoice={invoice} />
        {!isBusy(invoice.status) && <ExtractionPanel invoice={invoice} editable={editable} />}
        <AgentTrace steps={invoice.agent_trace} />
        <History invoice={invoice} />
        <DecisionBar key={invoice.status} invoice={invoice} user={user} />
      </div>
    </div>
  );
}

function InvoiceHeader({ invoice }: { invoice: InvoiceDetail }) {
  const status = STATUS[invoice.status];
  return (
    <header className="invoice-header">
      <Link to="/">Toutes les factures</Link>
      <h1>{invoice.invoice_number ?? invoice.filename}</h1>
      <p>
        {invoice.supplier_name && <span dir="auto">{invoice.supplier_name}</span>}
        {invoice.total && <strong className="number">{formatAmount(invoice.total)}</strong>}
        <Badge tone={status.tone}>{status.label}</Badge>
      </p>
    </header>
  );
}

function FailureNote({ invoice }: { invoice: InvoiceDetail }) {
  const queryClient = useQueryClient();
  const retry = useMutation({
    mutationFn: () => api.retry(invoice.id),
    onSuccess: (updated) => queryClient.setQueryData(["invoice", invoice.id], updated),
  });
  return (
    <div className="failure">
      <p role="alert">{invoice.error}</p>
      <button type="button" disabled={retry.isPending} onClick={() => retry.mutate()}>
        Relancer la lecture
      </button>
      <ErrorNote error={retry.error} />
    </div>
  );
}

function History({ invoice }: { invoice: InvoiceDetail }) {
  const tokens = invoice.llm_calls.reduce((n, c) => n + c.input_tokens + c.output_tokens, 0);
  const models = [...new Set(invoice.llm_calls.map((call) => call.model))].join(", ");
  return (
    <Section title="Historique">
      <ol className="history">
        {invoice.history.map((event, index) => (
          <li key={index}>
            <time dateTime={event.at}>{formatDateTime(event.at)}</time>
            <span>{labelOf(EVENT, event.action)}</span>
            <small>{event.actor}</small>
          </li>
        ))}
      </ol>
      {tokens > 0 && (
        <p className="muted">
          {invoice.llm_calls.length} appels à {models}, {tokens.toLocaleString("fr-FR")} tokens.
        </p>
      )}
    </Section>
  );
}
