import type { InvoiceDetail, Recommendation, TraceStep } from "../api/types";
import { formatAmount } from "../lib/format";
import { ACTION, ANOMALY, labelOf, TOOL } from "../lib/labels";
import { Badge, Section } from "./ui";

const ORIGIN: Record<Recommendation["origin"], string> = {
  AGENT: "Proposée par l'agent",
  RULES: "Déduite des contrôles",
  FALLBACK: "Prudence : l'agent n'a pas conclu",
};

export function RecommendationBlock({ value }: { value: Recommendation }) {
  const action = ACTION[value.action];
  return (
    <Section title="Recommandation" aside={<small>{ORIGIN[value.origin]}</small>}>
      <p className="verdict">
        <Badge tone={action.tone}>{action.label}</Badge>
      </p>
      {value.overridden_action && (
        <p className="guardrail">
          L'agent proposait « {ACTION[value.overridden_action].label.toLowerCase()} ». Un garde-fou
          a remplacé cette proposition ; le résumé ci-dessous reste celui de l'agent.
        </p>
      )}
      <p>{value.summary}</p>
      {value.root_cause !== value.summary && <p className="muted">{value.root_cause}</p>}
      {value.guardrail_notes.map((note) => (
        <p key={note} className="guardrail">
          Garde-fou appliqué. {note}
        </p>
      ))}
      {value.evidence.length > 0 && (
        <details>
          <summary>Éléments retenus ({value.evidence.length})</summary>
          <ul className="evidence">
            {value.evidence.map((item, index) => (
              <li key={index}>
                <strong>{labelOf(TOOL, item.source)}</strong> {item.finding}
              </li>
            ))}
          </ul>
        </details>
      )}
      {value.email_draft && <EmailDraft {...value.email_draft} />}
    </Section>
  );
}

function EmailDraft({ subject, body }: { subject: string; body: string }) {
  return (
    <details>
      <summary>Brouillon d'e-mail au fournisseur</summary>
      <div className="email" dir="auto">
        <strong>{subject}</strong>
        <p dir="auto">{body}</p>
      </div>
      <button
        type="button"
        className="quiet"
        onClick={() => void navigator.clipboard.writeText(`${subject}\n\n${body}`)}
      >
        Copier l'e-mail
      </button>
    </details>
  );
}

export function AnomalyList({ invoice }: { invoice: InvoiceDetail }) {
  if (invoice.anomalies.length === 0) return null;
  return (
    <Section title={`Anomalies (${invoice.anomalies.length})`}>
      <ul className="anomalies">
        {invoice.anomalies.map((anomaly, index) => (
          <li key={index} className={anomaly.severity === "BLOCKING" ? "blocking" : "warning"}>
            <div>
              <strong>{labelOf(ANOMALY, anomaly.code)}</strong>
              <small>{anomaly.severity === "BLOCKING" ? "Bloquante" : "À vérifier"}</small>
            </div>
            <p dir="auto">{anomaly.message}</p>
            <dl>
              <Fact label="Attendu" value={anomaly.expected} />
              <Fact label="Sur la facture" value={anomaly.actual} />
              <Fact label="Écart" value={anomaly.impact && formatAmount(anomaly.impact)} />
            </dl>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Fact({ label, value }: { label: string; value: string | null }) {
  if (!value) return null;
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

export function AgentTrace({ steps }: { steps: TraceStep[] }) {
  if (steps.length === 0) return null;
  return (
    <Section title="Recherches de l'agent">
      {steps.map((step, index) => (
        <details key={index} className="trace">
          <summary>
            {labelOf(TOOL, step.tool)}
            <small>{Object.values(step.arguments).filter(Boolean).join(", ")}</small>
            {step.failed && <Badge tone="danger">Échec</Badge>}
          </summary>
          <pre dir="ltr">{step.result}</pre>
        </details>
      ))}
    </Section>
  );
}
