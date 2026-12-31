import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { InvoiceStatus, Metrics } from "../api/types";
import { ErrorNote, Section } from "../components/ui";
import { EMPTY, formatAmount, formatShare } from "../lib/format";
import { ANOMALY, labelOf, STATUS } from "../lib/labels";

const REFRESH_MS = 15_000;

export function MetricsPage() {
  const { data, error } = useQuery({
    queryKey: ["metrics"],
    queryFn: api.metrics,
    refetchInterval: REFRESH_MS,
  });
  if (error) return <ErrorNote error={error} />;
  if (!data) return <p className="empty">Chargement des indicateurs…</p>;
  return (
    <div className="page">
      <h1>Pilotage</h1>
      <dl className="figures">
        <Figure
          label="Décisions conformes à la recommandation"
          value={formatShare(data.agreement_rate)}
          note={`${data.decided} décision${data.decided > 1 ? "s" : ""}`}
        />
        <Figure
          label="Factures traitées sans correction"
          value={formatShare(data.untouched_rate)}
          note="parmi les factures décidées"
        />
        <Figure
          label="Écarts contestés"
          value={formatAmount(data.contested_amount)}
          note="factures rejetées ou à corriger"
        />
        <Figure label="Temps d'analyse médian" value={seconds(data)} note="par facture" />
        <Figure
          label="Coût des modèles"
          value={formatAmount(data.llm_cost_usd, "$")}
          note={
            data.llm_calls_without_price > 0
              ? `${data.llm_calls_without_price} appels sans tarif connu`
              : "tous les appels ont un tarif"
          }
        />
      </dl>
      <div className="two-columns">
        <Section title="Factures par état">
          <Bars
            values={Object.entries(data.by_status).map(([status, count]) => ({
              label: STATUS[status as InvoiceStatus].label,
              count,
            }))}
          />
        </Section>
        <Section title="Anomalies les plus fréquentes">
          <Bars
            values={Object.entries(data.anomalies_by_code).map(([code, count]) => ({
              label: labelOf(ANOMALY, code),
              count,
            }))}
          />
        </Section>
      </div>
    </div>
  );
}

function Figure({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
      <small>{note}</small>
    </div>
  );
}

function Bars({ values }: { values: { label: string; count: number }[] }) {
  if (values.length === 0) return <p className="muted">Rien à afficher pour le moment.</p>;
  const highest = Math.max(...values.map((value) => value.count));
  return (
    <ul className="bars">
      {values
        .toSorted((a, b) => b.count - a.count)
        .map(({ label, count }) => (
          <li key={label}>
            <span>{label}</span>
            <span className="bar" style={{ width: `${(count / highest) * 100}%` }} />
            <span className="number">{count}</span>
          </li>
        ))}
    </ul>
  );
}

function seconds({ median_processing_seconds: value }: Metrics): string {
  return value == null
    ? EMPTY
    : `${value.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} s`;
}
