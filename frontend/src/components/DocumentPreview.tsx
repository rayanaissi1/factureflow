import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api } from "../api/client";
import { ErrorNote } from "./ui";

/** Le document exige un jeton : on le télécharge, puis on l'affiche depuis une URL locale. */
export function DocumentPreview({ id, filename }: { id: string; filename: string }) {
  const { data: blob, error } = useQuery({
    queryKey: ["document", id],
    queryFn: () => api.document(id),
    staleTime: Infinity,
  });
  const [url, setUrl] = useState<string>();

  useEffect(() => {
    if (!blob) return;
    const next = URL.createObjectURL(blob);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [blob]);

  if (error) return <ErrorNote error={error} />;
  if (!url || !blob) return <p className="empty">Chargement du document…</p>;
  if (blob.type === "application/pdf") {
    return <iframe title={`Document ${filename}`} src={`${url}#navpanes=0&view=FitH`} />;
  }
  return <img src={url} alt={`Document ${filename}`} />;
}
