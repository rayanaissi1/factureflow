import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { api } from "../api/client";
import type { User } from "../api/types";
import { ErrorNote } from "../components/ui";

export function LoginPage({ onLogin }: { onLogin: (user: User) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => api.login(username.trim(), password),
    onSuccess: onLogin,
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    login.mutate();
  }

  return (
    <main className="login">
      <form onSubmit={submit}>
        <h1>FactureFlow</h1>
        <p className="muted">Contrôle des factures fournisseurs</p>
        <label>
          Identifiant
          <input
            autoComplete="username"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </label>
        <label>
          Mot de passe
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        <ErrorNote error={login.error} />
        <button type="submit" className="primary" disabled={login.isPending}>
          Se connecter
        </button>
      </form>
    </main>
  );
}
