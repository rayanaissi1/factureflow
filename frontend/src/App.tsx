import { useQuery, useQueryClient } from "@tanstack/react-query";
import { NavLink, Route, Routes } from "react-router";

import { api, session } from "./api/client";
import type { User } from "./api/types";
import { ROLE } from "./lib/labels";
import { InvoicePage } from "./pages/InvoicePage";
import { InvoicesPage } from "./pages/InvoicesPage";
import { LoginPage } from "./pages/LoginPage";
import { MetricsPage } from "./pages/MetricsPage";

export function App() {
  const queryClient = useQueryClient();
  const { data: user, isPending } = useQuery({
    queryKey: ["me"],
    queryFn: () => (session.token ? api.me() : null),
    staleTime: Infinity,
  });

  if (isPending) return null;
  if (!user) return <LoginPage onLogin={(next) => queryClient.setQueryData(["me"], next)} />;

  function logout() {
    session.close();
    queryClient.clear();
    queryClient.setQueryData(["me"], null);
  }

  return (
    <>
      <Header user={user} onLogout={logout} />
      <main>
        <Routes>
          <Route path="/" element={<InvoicesPage />} />
          <Route path="/factures/:id" element={<InvoicePage user={user} />} />
          <Route path="/pilotage" element={<MetricsPage />} />
          <Route path="*" element={<p className="empty">Cette page n'existe pas.</p>} />
        </Routes>
      </main>
    </>
  );
}

function Header({ user, onLogout }: { user: User; onLogout: () => void }) {
  return (
    <header className="topbar">
      <span className="brand">FactureFlow</span>
      <nav>
        <NavLink to="/" end>
          Factures
        </NavLink>
        <NavLink to="/pilotage">Pilotage</NavLink>
      </nav>
      <span className="account">
        {user.full_name} <small>{ROLE[user.role]}</small>
      </span>
      <button type="button" className="quiet" onClick={onLogout}>
        Se déconnecter
      </button>
    </header>
  );
}
