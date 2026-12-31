const amountFormat = new Intl.NumberFormat("fr-FR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const dateFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium" });
const dateTimeFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "short", timeStyle: "short" });
const percentFormat = new Intl.NumberFormat("fr-FR", { style: "percent" });

export const EMPTY = "–";

export function formatAmount(value: string | null | undefined, currency = "DH"): string {
  return value == null || value === "" ? EMPTY : `${amountFormat.format(Number(value))} ${currency}`;
}

export function formatQuantity(value: string): string {
  return new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 3 }).format(Number(value));
}

/** Une date seule (« 2026-03-01 ») est lue en heure locale, pour ne pas reculer d'un jour. */
export function formatDate(value: string | null): string {
  return value ? dateFormat.format(new Date(`${value}T00:00:00`)) : EMPTY;
}

export function formatDateTime(value: string | null): string {
  return value ? dateTimeFormat.format(new Date(value)) : EMPTY;
}

export function formatShare(value: number | null): string {
  return value == null ? EMPTY : percentFormat.format(value);
}

/** Accepte « 1 234,50 » comme « 1234.50 ». Renvoie `null` si la saisie n'est pas un nombre. */
export function parseAmount(text: string): string | null {
  const cleaned = text.replace(/[\s\u00a0\u202f]/g, "").replace(",", ".");
  return /^\d+(\.\d+)?$/.test(cleaned) ? cleaned : null;
}
