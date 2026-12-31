import type { InvoiceStatus, RecommendedAction, Role } from "../api/types";

export type Tone = "neutral" | "progress" | "attention" | "danger" | "success";

export const STATUS: Record<InvoiceStatus, { label: string; tone: Tone }> = {
  RECEIVED: { label: "Reçue", tone: "progress" },
  PROCESSING: { label: "En analyse", tone: "progress" },
  AWAITING_REVIEW: { label: "À valider", tone: "attention" },
  FAILED: { label: "Lecture impossible", tone: "danger" },
  APPROVED: { label: "Approuvée", tone: "success" },
  REJECTED: { label: "Rejetée", tone: "neutral" },
  CORRECTION_REQUESTED: { label: "Correction demandée", tone: "neutral" },
};

export const ACTION: Record<RecommendedAction, { label: string; tone: Tone }> = {
  APPROVE: { label: "Approuver", tone: "success" },
  REQUEST_CORRECTION: { label: "Demander une correction", tone: "attention" },
  REJECT: { label: "Rejeter", tone: "danger" },
  ESCALATE: { label: "Transmettre à un responsable", tone: "danger" },
};

export const ROLE: Record<Role, string> = { ACCOUNTANT: "Comptable", MANAGER: "Responsable" };

export const TOOL: Record<string, string> = {
  get_supplier_profile: "Fiche fournisseur",
  get_purchase_order: "Bon de commande",
  find_purchase_orders: "Commandes du fournisseur",
  get_goods_receipts: "Bons de réception",
  search_invoices: "Factures déjà enregistrées",
  facture: "Facture",
};

export const ANOMALY: Record<string, string> = {
  MISSING_FIELD: "Champ manquant",
  LINE_TOTAL_MISMATCH: "Total de ligne faux",
  SUBTOTAL_MISMATCH: "Total HT faux",
  VAT_MISMATCH: "TVA fausse",
  TOTAL_MISMATCH: "Total TTC faux",
  UNUSUAL_VAT_RATE: "Taux de TVA inhabituel",
  INVALID_ICE: "ICE invalide",
  INVALID_DATES: "Dates incohérentes",
  UNKNOWN_SUPPLIER: "Fournisseur inconnu",
  BANK_ACCOUNT_CHANGED: "RIB modifié",
  BANK_ACCOUNT_UNCLEAR: "RIB à vérifier",
  DUPLICATE_INVOICE: "Doublon",
  PROBABLE_DUPLICATE: "Doublon possible",
  PO_MISSING: "Commande non citée",
  PO_NOT_FOUND: "Commande introuvable",
  PO_SUPPLIER_MISMATCH: "Commande d'un autre fournisseur",
  ITEM_NOT_ORDERED: "Article non commandé",
  PRICE_MISMATCH: "Prix trop élevé",
  QUANTITY_EXCEEDS_RECEIVED: "Quantité non reçue",
  SUSPICIOUS_CONTENT: "Texte suspect",
};

export const EVENT: Record<string, string> = {
  UPLOADED: "Document envoyé",
  AWAITING_REVIEW: "Analyse terminée",
  FAILED: "Lecture impossible",
  CORRECTED: "Données corrigées",
  RETRIED: "Analyse relancée",
  APPROVE: "Facture approuvée",
  REJECT: "Facture rejetée",
  REQUEST_CORRECTION: "Correction demandée",
};

export const FIELD: Record<string, string> = {
  supplier_name: "Fournisseur",
  supplier_ice: "ICE",
  invoice_number: "Numéro de facture",
  po_number: "Bon de commande",
  issue_date: "Date d'émission",
  due_date: "Échéance",
  supplier_rib: "RIB",
  subtotal: "Total HT",
  vat_total: "Total TVA",
  total: "Total TTC",
  lines: "Lignes",
  notes: "Remarque",
};

/** Un code inconnu du front reste affiché plutôt que masqué. */
export function labelOf(labels: Record<string, string>, key: string): string {
  return labels[key] ?? key;
}
