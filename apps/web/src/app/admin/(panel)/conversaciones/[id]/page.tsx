"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Estado } from "@/components/estado";
import { api, type Esquemas } from "@/lib/api";
import { fechaHora, ms, usd } from "@/lib/formato";

type Detalle = Esquemas["ConversacionDetalleOut"];
type Turno = Esquemas["TurnoOut"];

function Json({ valor }: { valor: unknown }) {
  return (
    <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-900 p-2 text-[11px] leading-snug text-slate-100">
      {JSON.stringify(valor, null, 2)}
    </pre>
  );
}

function Traza({ turno }: { turno: Turno }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Turno {turno.numero}</span>
        <Estado valor={turno.resultado} />
        <span className="text-xs text-slate-500">
          {turno.modelo} · {turno.pasos} pasos · {ms(turno.latencia_ms)} · {turno.tokens_entrada}/
          {turno.tokens_salida} tokens · {usd(turno.costo_usd)}
        </span>
      </div>
      {turno.herramientas.length === 0 ? (
        <p className="mt-2 text-xs text-slate-500">Sin herramientas.</p>
      ) : (
        <ol className="mt-2 space-y-2">
          {turno.herramientas.map((h, i) => (
            <li
              key={i}
              className={
                "rounded border p-2 " +
                (h.bloqueada ? "border-red-300 bg-red-50" : "border-slate-200 bg-slate-50")
              }
            >
              <details>
                <summary className="flex cursor-pointer flex-wrap items-center gap-2">
                  <span className="text-xs text-slate-400">paso {h.paso}</span>
                  <code className="font-medium">{h.nombre}</code>
                  <Estado valor={h.resultado} />
                  <span className="text-xs text-slate-500">{ms(h.latencia_ms)}</span>
                  {h.error && <span className="w-full text-xs text-red-800">{h.error}</span>}
                </summary>
                <div className="mt-2 grid gap-2 md:grid-cols-2">
                  <div>
                    <p className="mb-1 text-xs text-slate-500">Entrada (lo que pidió el modelo)</p>
                    <Json valor={h.entrada} />
                  </div>
                  <div>
                    <p className="mb-1 text-xs text-slate-500">Salida (lo que recibió)</p>
                    <Json valor={h.salida} />
                  </div>
                </div>
              </details>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export default function PaginaConversacion() {
  const { id } = useParams<{ id: string }>();
  const [detalle, setDetalle] = useState<Detalle | null>(null);
  const [noExiste, setNoExiste] = useState(false);

  useEffect(() => {
    api
      .GET("/admin/conversaciones/{conversacion_id}", { params: { path: { conversacion_id: id } } })
      .then(({ data }) => (data ? setDetalle(data) : setNoExiste(true)));
  }, [id]);

  if (noExiste) return <p>Esa conversación no existe.</p>;
  if (!detalle) return <p className="text-slate-500">Cargando…</p>;

  return (
    <>
      <Link href="/admin/conversaciones" className="text-sm text-marca underline">
        ← Conversaciones
      </Link>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">Conversación del {fechaHora(detalle.creada)}</h1>
        <Estado valor={detalle.estado} />
        {detalle.telefono_cliente && (
          <span className="text-sm text-slate-500">Cliente: {detalle.telefono_cliente}</span>
        )}
      </div>
      {detalle.motivo_escalamiento && (
        <p className="mt-2 rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Escalada: {detalle.motivo_escalamiento}
        </p>
      )}

      <div className="mt-4 grid gap-6 lg:grid-cols-2">
        <section>
          <h2 className="mb-2 font-medium">Lo que vio el cliente</h2>
          <div className="space-y-2 rounded-xl bg-slate-100 p-3">
            {detalle.mensajes.map((m, i) => (
              <div key={i} className={m.rol === "usuario" ? "text-right" : ""}>
                <div
                  className={
                    "inline-block max-w-[90%] whitespace-pre-wrap rounded-xl px-3 py-2 text-left text-sm " +
                    (m.rol === "usuario" ? "bg-marca text-white" : "bg-white")
                  }
                >
                  {m.texto}
                </div>
              </div>
            ))}
          </div>
        </section>
        <section>
          <h2 className="mb-2 font-medium">Lo que hizo el agente</h2>
          <div className="space-y-3">
            {detalle.turnos.map((t) => (
              <Traza key={t.id} turno={t} />
            ))}
          </div>
        </section>
      </div>
    </>
  );
}
