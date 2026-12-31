import type {
  Decision,
  Extraction,
  InvoiceDetail,
  InvoicePage,
  InvoiceStatus,
  InvoiceSummary,
  Metrics,
  User,
} from "./types";

const TOKEN_KEY = "factureflow.token";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** `sessionStorage` : la session se ferme avec l'onglet, utile sur un poste partagé. */
export const session = {
  get token() {
    return sessionStorage.getItem(TOKEN_KEY);
  },
  open(token: string) {
    sessionStorage.setItem(TOKEN_KEY, token);
  },
  close() {
    sessionStorage.removeItem(TOKEN_KEY);
  },
};

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (session.token) headers.set("Authorization", `Bearer ${session.token}`);
  if (typeof init.body === "string") headers.set("Content-Type", "application/json");

  let response: Response;
  try {
    response = await fetch(`/api${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Le serveur ne répond pas. Vérifiez votre connexion, puis réessayez.");
  }
  if (!response.ok) throw new ApiError(response.status, await readError(response));
  return response;
}

export async function readError(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null);
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  // Erreur de validation FastAPI : une liste d'objets { loc, msg }.
  if (Array.isArray(detail)) {
    const fields = detail.map((item: { loc?: unknown[] }) => item.loc?.slice(1).join(" › "));
    return `Valeur invalide : ${fields.filter(Boolean).join(", ")}.`;
  }
  return `Le serveur a répondu par une erreur (${response.status}).`;
}

async function json<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body !== undefined) init.body = JSON.stringify(body);
  return (await send(path, init)).json() as Promise<T>;
}

export interface InvoiceFilters {
  status: InvoiceStatus | null;
  text: string;
  offset: number;
}

export const PAGE_SIZE = 25;

export const api = {
  async login(username: string, password: string): Promise<User> {
    const result = await json<{ access_token: string; user: User }>("/auth/login", "POST", {
      username,
      password,
    });
    session.open(result.access_token);
    return result.user;
  },
  me: () => json<User>("/auth/me"),
  metrics: () => json<Metrics>("/metrics"),
  invoices({ status, text, offset }: InvoiceFilters) {
    const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (status) query.set("status", status);
    if (text) query.set("q", text);
    return json<InvoicePage>(`/invoices?${query}`);
  },
  invoice: (id: string) => json<InvoiceDetail>(`/invoices/${id}`),
  document: async (id: string) => (await send(`/invoices/${id}/document`)).blob(),
  async upload(file: File): Promise<InvoiceSummary> {
    const body = new FormData();
    body.set("file", file);
    return (await send("/invoices", { method: "POST", body })).json() as Promise<InvoiceSummary>;
  },
  correct: (id: string, extraction: Extraction) =>
    json<InvoiceDetail>(`/invoices/${id}/extraction`, "PUT", extraction),
  retry: (id: string) => json<InvoiceDetail>(`/invoices/${id}/retry`, "POST"),
  decide: (id: string, decision: Decision, comment: string) =>
    json<InvoiceDetail>(`/invoices/${id}/decision`, "POST", { decision, comment }),
};
