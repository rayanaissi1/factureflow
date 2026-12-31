import { describe, expect, it } from "vitest";

import { ApiError, readError } from "../api/client";
import { EMPTY, formatAmount, formatDate, parseAmount } from "./format";

const spaces = /[\u00a0\u202f]/g;

describe("format", () => {
  it("affiche les montants à la française", () => {
    expect(formatAmount("1234.5").replace(spaces, " ")).toBe("1 234,50 DH");
    expect(formatAmount(null)).toBe(EMPTY);
    expect(formatAmount("0")).toBe("0,00 DH");
  });

  it("ne décale pas les dates d'un jour", () => {
    expect(formatDate("2026-03-01")).toContain("1 mars 2026");
  });

  it("accepte les deux écritures d'un nombre et refuse le reste", () => {
    expect(parseAmount("1 234,50")).toBe("1234.50");
    expect(parseAmount("1234.50")).toBe("1234.50");
    expect(parseAmount("12a")).toBeNull();
    expect(parseAmount("-5")).toBeNull();
    expect(parseAmount("")).toBeNull();
  });
});

describe("readError", () => {
  const respond = (body: unknown, status = 422) =>
    new Response(JSON.stringify(body), { status });

  it("reprend le message métier de l'API", async () => {
    expect(await readError(respond({ detail: "Déjà envoyé." }))).toBe("Déjà envoyé.");
  });

  it("nomme les champs refusés par la validation", async () => {
    const body = { detail: [{ loc: ["body", "total"], msg: "x" }] };
    expect(await readError(respond(body))).toBe("Valeur invalide : total.");
  });

  it("reste lisible si la réponse n'est pas du JSON", async () => {
    expect(await readError(new Response("<html>", { status: 502 }))).toContain("502");
    expect(new ApiError(502, "x")).toBeInstanceOf(Error);
  });
});
