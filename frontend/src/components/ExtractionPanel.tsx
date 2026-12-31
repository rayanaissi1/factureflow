import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { api } from "../api/client";
import type { Extraction, InvoiceDetail, InvoiceLine } from "../api/types";
import { formatAmount, formatDate, formatQuantity, parseAmount } from "../lib/format";
import { FIELD, labelOf } from "../lib/labels";
import { ErrorNote, Section } from "./ui";

const TEXT_FIELDS = [
  "supplier_name",
  "supplier_ice",
  "invoice_number",
  "po_number",
  "supplier_rib",
] as const;
const DATE_FIELDS = ["issue_date", "due_date"] as const;
const AMOUNT_FIELDS = ["subtotal", "vat_total", "total"] as const;
const LINE_NUMBERS = ["quantity", "unit_price", "vat_rate", "line_total"] as const;

const EMPTY_EXTRACTION: Extraction = {
  language: "fr",
  invoice_number: null,
  supplier_name: null,
  supplier_ice: null,
  supplier_rib: null,
  issue_date: null,
  due_date: null,
  po_number: null,
  currency: "MAD",
  lines: [],
  subtotal: null,
  vat_total: null,
  total: null,
  notes: null,
};
const EMPTY_LINE: InvoiceLine = {
  reference: null,
  description: "",
  quantity: "",
  unit_price: "",
  vat_rate: "20",
  line_total: "",
};

export function ExtractionPanel({
  invoice,
  editable,
}: {
  invoice: InvoiceDetail;
  editable: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const { extraction } = invoice;

  if (editing) {
    return (
      <Section title="Corriger les données lues">
        <ExtractionForm
          id={invoice.id}
          initial={extraction ?? EMPTY_EXTRACTION}
          onClose={() => setEditing(false)}
        />
      </Section>
    );
  }
  const editButton = editable && (
    <button type="button" className="quiet" onClick={() => setEditing(true)}>
      {extraction ? "Corriger" : "Saisir les données"}
    </button>
  );
  return (
    <Section title="Données lues" aside={editButton}>
      {extraction ? (
        <ExtractionView value={extraction} corrected={invoice.corrected_fields} />
      ) : (
        <p className="muted">Aucune donnée n'a pu être lue sur ce document.</p>
      )}
    </Section>
  );
}

function ExtractionView({ value, corrected }: { value: Extraction; corrected: string[] }) {
  return (
    <>
      <dl className="fields">
        {TEXT_FIELDS.map((name) => (
          <Field key={name} name={name} value={value[name]} />
        ))}
        {DATE_FIELDS.map((name) => (
          <Field key={name} name={name} value={formatDate(value[name])} />
        ))}
      </dl>
      <div className="scroll">
        <table className="lines">
          <thead>
            <tr>
              <th>Réf.</th>
              <th>Désignation</th>
              <th className="number">Qté</th>
              <th className="number">P.U. HT</th>
              <th className="number">TVA</th>
              <th className="number">Total HT</th>
            </tr>
          </thead>
          <tbody>
            {value.lines.map((line, index) => (
              <tr key={index}>
                <td>{line.reference}</td>
                <td dir="auto">{line.description}</td>
                <td className="number">{formatQuantity(line.quantity)}</td>
                <td className="number">{formatAmount(line.unit_price, "")}</td>
                <td className="number">{formatQuantity(line.vat_rate)} %</td>
                <td className="number">{formatAmount(line.line_total, "")}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            {AMOUNT_FIELDS.map((name) => (
              <tr key={name} className={name === "total" ? "grand-total" : undefined}>
                <th colSpan={5}>{FIELD[name]}</th>
                <td className="number">{formatAmount(value[name])}</td>
              </tr>
            ))}
          </tfoot>
        </table>
      </div>
      {value.notes && (
        <p className="note" dir="auto">
          {value.notes}
        </p>
      )}
      {corrected.length > 0 && (
        <p className="muted">
          Corrigé à la main : {corrected.map((name) => labelOf(FIELD, name)).join(", ")}.
        </p>
      )}
    </>
  );
}

function Field({ name, value }: { name: string; value: string | null }) {
  return (
    <div>
      <dt>{FIELD[name]}</dt>
      <dd dir="auto">{value || "–"}</dd>
    </div>
  );
}

function ExtractionForm({
  id,
  initial,
  onClose,
}: {
  id: string;
  initial: Extraction;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState(initial);
  const [invalid, setInvalid] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (value: Extraction) => api.correct(id, value),
    onSuccess: (invoice) => {
      queryClient.setQueryData(["invoice", id], invoice);
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
      onClose();
    },
  });

  const set = (changes: Partial<Extraction>) => setForm((current) => ({ ...current, ...changes }));
  const setLine = (index: number, changes: Partial<InvoiceLine>) =>
    set({ lines: form.lines.map((line, i) => (i === index ? { ...line, ...changes } : line)) });

  function submit(event: FormEvent) {
    event.preventDefault();
    const result = normalise(form);
    if (typeof result === "string") return setInvalid(result);
    setInvalid(null);
    save.mutate(result);
  }

  return (
    <form onSubmit={submit} className="extraction-form">
      <div className="form-grid">
        {TEXT_FIELDS.map((name) => (
          <label key={name}>
            {FIELD[name]}
            <input
              dir="auto"
              value={form[name] ?? ""}
              onChange={(event) => set({ [name]: event.target.value || null })}
            />
          </label>
        ))}
        {DATE_FIELDS.map((name) => (
          <label key={name}>
            {FIELD[name]}
            <input
              type="date"
              value={form[name] ?? ""}
              onChange={(event) => set({ [name]: event.target.value || null })}
            />
          </label>
        ))}
        {AMOUNT_FIELDS.map((name) => (
          <label key={name}>
            {FIELD[name]}
            <input
              inputMode="decimal"
              value={form[name] ?? ""}
              onChange={(event) => set({ [name]: event.target.value || null })}
            />
          </label>
        ))}
      </div>
      <div className="scroll">
        <table className="lines editing">
          <thead>
            <tr>
              <th>Réf.</th>
              <th>Désignation</th>
              <th>Qté</th>
              <th>P.U. HT</th>
              <th>TVA %</th>
              <th>Total HT</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {form.lines.map((line, index) => (
              <tr key={index}>
                <td>
                  <input
                    aria-label={`Référence, ligne ${index + 1}`}
                    value={line.reference ?? ""}
                    onChange={(event) => setLine(index, { reference: event.target.value || null })}
                  />
                </td>
                <td>
                  <input
                    dir="auto"
                    aria-label={`Désignation, ligne ${index + 1}`}
                    value={line.description}
                    onChange={(event) => setLine(index, { description: event.target.value })}
                  />
                </td>
                {LINE_NUMBERS.map((name) => (
                  <td key={name}>
                    <input
                      inputMode="decimal"
                      aria-label={`${NUMBER_LABEL[name]}, ligne ${index + 1}`}
                      value={line[name]}
                      onChange={(event) => setLine(index, { [name]: event.target.value })}
                    />
                  </td>
                ))}
                <td>
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => set({ lines: form.lines.filter((_, i) => i !== index) })}
                  >
                    Retirer
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button
        type="button"
        className="quiet"
        onClick={() => set({ lines: [...form.lines, EMPTY_LINE] })}
      >
        Ajouter une ligne
      </button>
      <ErrorNote error={invalid ? new Error(invalid) : save.error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={save.isPending}>
          Enregistrer et relancer les contrôles
        </button>
        <button type="button" onClick={onClose}>
          Annuler
        </button>
      </div>
    </form>
  );
}

const NUMBER_LABEL: Record<(typeof LINE_NUMBERS)[number], string> = {
  quantity: "Quantité",
  unit_price: "Prix unitaire",
  vat_rate: "Taux de TVA",
  line_total: "Total",
};

/** Convertit les nombres saisis à la française. Renvoie un message si l'un d'eux est invalide. */
function normalise(form: Extraction): Extraction | string {
  const result = structuredClone(form);
  for (const name of AMOUNT_FIELDS) {
    const text = form[name];
    if (text === null) continue;
    const amount = parseAmount(text);
    if (amount === null) return `« ${text} » n'est pas un montant valide (${FIELD[name]}).`;
    result[name] = amount;
  }
  for (const [index, line] of result.lines.entries()) {
    for (const name of LINE_NUMBERS) {
      const amount = parseAmount(line[name]);
      if (amount === null) {
        return `Ligne ${index + 1} : renseignez un nombre dans « ${NUMBER_LABEL[name]} ».`;
      }
      line[name] = amount;
    }
  }
  return result;
}
