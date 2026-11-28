"use client";

import { useEffect, useState } from "react";

import { api, type Esquemas } from "@/lib/api";
import { ms, porcentaje, usd } from "@/lib/formato";

type Metricas = Esquemas["MetricasOut"];

function Tarjeta(props: { titulo: string; valor: string; detalle: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <p className="text-sm text-slate-500">{props.titulo}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{props.valor}</p>
      <p className="mt-2 text-xs leading-snug text-slate-500">{props.detalle}</p>
    </div>
  );
}

export default function PaginaMetricas() {
  const [m, setM] = useState<Metricas | null>(null);

  useEffect(() => {
    api.GET("/admin/metricas", { params: { query: { dias: 30 } } }).then(({ data }) => {
      if (data) setM(data);
    });
  }, []);

  if (!m) return <p className="text-slate-500">Cargando métricas…</p>;

  return (
    <>
      <h1 className="text-xl font-semibold">Últimos {m.dias} días</h1>
      <p className="mt-1 text-sm text-slate-500">
        Se cuentan las conversaciones en que el cliente escribió al menos una vez.
      </p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Tarjeta
          titulo="Conversaciones"
          valor={String(m.conversaciones)}
          detalle={`${m.turnos} ${m.turnos === 1 ? "mensaje" : "mensajes"} del cliente ${m.turnos === 1 ? "respondido" : "respondidos"}.`}
        />
        <Tarjeta
          titulo="Resueltas sin humano"
          valor={porcentaje(m.tasa_resolucion)}
          detalle={`${m.resueltas_sin_humano} sin derivar a una persona ni dejar algo por aprobar.`}
        />
        <Tarjeta
          titulo="Escalamiento"
          valor={porcentaje(m.tasa_escalamiento)}
          detalle={`${m.escaladas} derivadas a una persona del equipo.`}
        />
        <Tarjeta
          titulo="Reservas creadas por el agente"
          valor={String(m.reservas_agente)}
          detalle="Incluye las que después se cancelaron."
        />
        <Tarjeta
          titulo="Bloqueos de guardrails"
          valor={String(m.bloqueos_guardrails)}
          detalle="Llamadas a herramientas que el backend rechazó (confirmación, teléfono, reglas)."
        />
        <Tarjeta
          titulo="Por aprobar"
          valor={String(m.acciones_pendientes)}
          detalle="Cambios con menos de 24 h y 3.ª reserva futura, esperando a una persona."
        />
        <Tarjeta
          titulo="Costo promedio por conversación"
          valor={usd(m.costo_promedio_usd)}
          detalle={
            m.conversaciones_costo_desconocido > 0
              ? `${m.conversaciones_costo_desconocido} con precio de modelo desconocido, no incluidas.`
              : "Estimado con el precio de lista del modelo."
          }
        />
        <Tarjeta
          titulo="Latencia por respuesta"
          valor={`${ms(m.latencia_p50_ms)} · ${ms(m.latencia_p95_ms)}`}
          detalle="p50 · p95: la mitad responde en menos que el primero; el 95%, en menos que el segundo."
        />
      </div>
    </>
  );
}
