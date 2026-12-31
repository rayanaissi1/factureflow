import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans-arabic/arabic-400.css";
import "@fontsource/ibm-plex-sans-arabic/arabic-600.css";
import "./styles.css";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";

import { ApiError, session } from "./api/client";
import { App } from "./App";

/** Session expirée : on oublie le jeton, et l'application revient à l'écran de connexion. */
function closeExpiredSession(error: Error) {
  if (error instanceof ApiError && error.status === 401 && session.token) {
    session.close();
    queryClient.setQueryData(["me"], null);
  }
}

const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: closeExpiredSession }),
  mutationCache: new MutationCache({ onError: closeExpiredSession }),
  defaultOptions: {
    queries: {
      retry: (failures, error) => failures < 2 && !(error instanceof ApiError && error.status > 0),
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
