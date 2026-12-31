import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import type { Decision, InvoiceDetail, User } from "../api/types";
import { formatDateTime } from "../lib/format";
import { STATUS } from "../lib/labels";
import { ErrorNote } from "./ui";

const MIN_COMMENT = 10;

export function DecisionBar({ invoice, user }: { invoice: InvoiceDetail; user: User }) {
  const queryClient = useQueryClient();
  const [comment, setComment] = useState("");
  const key = ["invoice", invoice.id];
  const decide = useMutation({
    mutationFn: (decision: Decision) => api.decide(invoice.id, decision, comment),
    onSuccess: (updated) => queryClient.setQueryData(key, updated),
    // Un refus signale souvent que la facture a changé entre-temps : on la relit.
    onError: () => void queryClient.invalidateQueries({ queryKey: key }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["invoices"] }),
  });

  if (invoice.decided_at) {
    return (
      <footer className="decision done">
        <strong>{STATUS[invoice.status].label}</strong> par {invoice.decided_by}, le{" "}
        {formatDateTime(invoice.decided_at)}.
        {invoice.decision_comment && <q>{invoice.decision_comment}</q>}
      </footer>
    );
  }
  const failed = invoice.status === "FAILED";
  if (invoice.status !== "AWAITING_REVIEW" && !failed) return null;

  const blocking = invoice.anomalies.some((anomaly) => anomaly.severity === "BLOCKING");
  const justified = comment.trim().length >= MIN_COMMENT;
  const mayApprove = !blocking || user.role === "MANAGER";
  return (
    <footer className="decision">
      <label>
        Commentaire
        <textarea
          rows={2}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          placeholder="Motif de la décision"
        />
      </label>
      <p className="muted">{hint(blocking, mayApprove, failed)}</p>
      <ErrorNote error={decide.error} />
      <div className="actions">
        {!failed && (
          <>
            <button
              type="button"
              className="primary"
              disabled={decide.isPending || !mayApprove || (blocking && !justified)}
              onClick={() => decide.mutate("APPROVE")}
            >
              Approuver
            </button>
            <button
              type="button"
              disabled={decide.isPending || !justified}
              onClick={() => decide.mutate("REQUEST_CORRECTION")}
            >
              Demander une correction
            </button>
          </>
        )}
        <button
          type="button"
          className="danger"
          disabled={decide.isPending || !justified}
          onClick={() => decide.mutate("REJECT")}
        >
          Rejeter
        </button>
      </div>
    </footer>
  );
}

function hint(blocking: boolean, mayApprove: boolean, failed: boolean): string {
  const rule = `Un commentaire d'au moins ${MIN_COMMENT} caractères est requis`;
  if (failed) return `${rule} pour rejeter.`;
  if (!mayApprove) return `Seul un responsable peut approuver cette facture. ${rule} pour les autres décisions.`;
  if (blocking) return `${rule} pour toute décision, car une anomalie est bloquante.`;
  return `${rule} pour rejeter ou demander une correction.`;
}
