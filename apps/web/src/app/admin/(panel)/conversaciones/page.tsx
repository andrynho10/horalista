"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Estado } from "@/components/estado";
import { api, type Esquemas } from "@/lib/api";
import { fechaHora, usd } from "@/lib/formato";

export default function PaginaConversaciones() {
  const [lista, setLista] = useState<Esquemas["ConversacionResumenOut"][] | null>(null);

  useEffect(() => {
    api.GET("/admin/conversaciones").then(({ data }) => data && setLista(data));
  }, []);

  if (!lista) return <p className="text-slate-500">Cargando conversaciones…</p>;

  return (
    <>
      <h1 className="text-xl font-semibold">Conversaciones</h1>
      {lista.length === 0 ? (
        <p className="mt-4 text-slate-500">Todavía no hay conversaciones con mensajes.</p>
      ) : (
        <ul className="mt-4 divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white">
          {lista.map((c) => (
            <li key={c.id}>
              <Link
                href={`/admin/conversaciones/${c.id}`}
                className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-slate-50"
              >
                <span className="w-32 text-sm text-slate-500">{fechaHora(c.creada)}</span>
                <Estado valor={c.estado} />
                <span className="min-w-0 flex-1 truncate text-sm">{c.ultimo_mensaje}</span>
                <span className="text-xs text-slate-500">
                  {c.turnos} turnos · {usd(c.costo_usd)}
                  {c.bloqueos > 0 && (
                    <span className="ml-2 rounded bg-red-100 px-1.5 py-0.5 text-red-800">
                      {c.bloqueos} bloqueos
                    </span>
                  )}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
