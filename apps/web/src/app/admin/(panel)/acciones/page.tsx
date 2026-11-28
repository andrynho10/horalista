"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Estado } from "@/components/estado";
import { api, mensajeError, type Esquemas } from "@/lib/api";
import { fechaHora } from "@/lib/formato";

type Accion = Esquemas["AccionOut"];

export default function PaginaAcciones() {
  const [acciones, setAcciones] = useState<Accion[] | null>(null);
  const [errores, setErrores] = useState<Record<number, string>>({});
  const [ocupada, setOcupada] = useState<number | null>(null);
  const [version, setVersion] = useState(0); // bump to reload after approving or rejecting

  useEffect(() => {
    api.GET("/admin/acciones").then(({ data }) => data && setAcciones(data));
  }, [version]);

  async function resolver(accion: Accion, decision: "aprobar" | "rechazar") {
    setOcupada(accion.id);
    const ruta =
      decision === "aprobar"
        ? "/admin/acciones/{accion_id}/aprobar"
        : "/admin/acciones/{accion_id}/rechazar";
    const { error } = await api.POST(ruta, { params: { path: { accion_id: accion.id } } });
    setOcupada(null);
    if (error) {
      // 409: a rule no longer holds (e.g. the slot was taken meanwhile). It stays pending.
      setErrores((e) => ({ ...e, [accion.id]: mensajeError(error) }));
      return;
    }
    setVersion((v) => v + 1);
  }

  if (!acciones) return <p className="text-slate-500">Cargando…</p>;

  return (
    <>
      <h1 className="text-xl font-semibold">Por aprobar</h1>
      <p className="mt-1 text-sm text-slate-500">
        Cambios con menos de 24 h de anticipación y terceras reservas futuras. Al aprobar se vuelven
        a revisar todas las reglas: si la hora ya se ocupó, no se ejecuta.
      </p>
      {acciones.length === 0 ? (
        <p className="mt-6 text-slate-500">No hay nada pendiente.</p>
      ) : (
        <ul className="mt-4 space-y-3">
          {acciones.map((a) => (
            <li key={a.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Estado valor={a.estado} />
                <code className="text-xs text-slate-500">{a.tipo}</code>
                <span className="text-xs text-slate-500">{fechaHora(a.creada)}</span>
                {a.conversacion_id && (
                  <Link
                    href={`/admin/conversaciones/${a.conversacion_id}`}
                    className="text-xs text-marca underline"
                  >
                    ver conversación
                  </Link>
                )}
              </div>
              <p className="mt-2 font-medium">{a.resumen}</p>
              <p className="mt-1 text-sm text-slate-600">Motivo: {a.motivo}</p>
              {errores[a.id] && (
                <p role="alert" className="mt-2 text-sm text-red-700">
                  No se pudo aprobar: {errores[a.id]}
                </p>
              )}
              <div className="mt-3 flex gap-2">
                <button
                  disabled={ocupada === a.id}
                  onClick={() => resolver(a, "aprobar")}
                  className="rounded-md bg-marca px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
                >
                  Aprobar
                </button>
                <button
                  disabled={ocupada === a.id}
                  onClick={() => resolver(a, "rechazar")}
                  className="rounded-md border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-50"
                >
                  Rechazar
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
