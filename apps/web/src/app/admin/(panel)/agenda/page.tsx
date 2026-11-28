"use client";

import { useEffect, useState } from "react";

import { api, type Esquemas } from "@/lib/api";
import {
  aMinutos,
  DIAS,
  diaSemana,
  hora,
  minutosDelDia,
  moverSemana,
  sumarDias,
} from "@/lib/formato";

type Agenda = Esquemas["AgendaOut"];
type Profesional = Esquemas["ProfesionalAgendaOut"];

const PX_POR_MINUTO = 1.2; // a 30-min booking fits two lines

function rango(profesional: Profesional): [number, number] {
  const inicios = profesional.horarios.map((h) => aMinutos(h.inicio));
  const fines = profesional.horarios.map((h) => aMinutos(h.fin));
  if (inicios.length === 0) return [9 * 60, 18 * 60];
  return [Math.floor(Math.min(...inicios) / 60) * 60, Math.ceil(Math.max(...fines) / 60) * 60];
}

function Semana({ profesional, desde }: { profesional: Profesional; desde: string }) {
  const [inicio, fin] = rango(profesional);
  const alto = (fin - inicio) * PX_POR_MINUTO;
  const horas = Array.from({ length: (fin - inicio) / 60 + 1 }, (_, i) => inicio + i * 60);
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
      <div className="grid min-w-[760px] grid-cols-[3.5rem_repeat(7,1fr)]">
        <div />
        {DIAS.map((dia, i) => (
          <div key={dia} className="border-b border-l border-slate-200 px-2 py-2 text-sm font-medium">
            {dia} <span className="text-slate-400">{Number(sumarDias(desde, i).slice(8))}</span>
          </div>
        ))}
        <div className="relative" style={{ height: alto }}>
          {horas.map((m) => (
            <span
              key={m}
              className="absolute right-2 -translate-y-1/2 text-xs text-slate-400"
              style={{ top: (m - inicio) * PX_POR_MINUTO }}
            >
              {String(m / 60).padStart(2, "0")}:00
            </span>
          ))}
        </div>
        {DIAS.map((dia, i) => (
          <div key={dia} className="relative border-l border-slate-200 bg-slate-100" style={{ height: alto }}>
            {profesional.horarios
              .filter((h) => h.dia_semana === i)
              .map((h) => (
                <div
                  key={h.inicio}
                  className="absolute inset-x-0 bg-white"
                  style={{
                    top: (aMinutos(h.inicio) - inicio) * PX_POR_MINUTO,
                    height: (aMinutos(h.fin) - aMinutos(h.inicio)) * PX_POR_MINUTO,
                  }}
                  title={`Atiende ${h.inicio}–${h.fin}`}
                />
              ))}
            {profesional.reservas
              .filter((r) => diaSemana(r.inicio) === i)
              .map((r) => {
                const desdeMin = minutosDelDia(r.inicio);
                const cancelada = r.estado === "cancelada";
                return (
                  <div
                    key={r.id}
                    className={
                      "absolute inset-x-1 overflow-hidden rounded-md border px-1.5 py-0.5 text-xs leading-tight " +
                      (cancelada
                        ? "border-slate-300 bg-slate-50 text-slate-400 line-through"
                        : r.origen === "agente"
                          ? "border-marca bg-teal-50 text-teal-900"
                          : "border-indigo-300 bg-indigo-50 text-indigo-900")
                    }
                    style={{
                      top: (desdeMin - inicio) * PX_POR_MINUTO,
                      height: Math.max(18, (minutosDelDia(r.fin) - desdeMin) * PX_POR_MINUTO),
                    }}
                    title={`${hora(r.inicio)}–${hora(r.fin)} ${r.servicio} · ${r.cliente} ${r.telefono} · ${r.estado} · origen: ${r.origen}`}
                  >
                    <span className="font-medium">{hora(r.inicio)}</span> {r.servicio}
                    <span className="block truncate">{r.cliente}</span>
                  </div>
                );
              })}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function PaginaAgenda() {
  const [semana, setSemana] = useState<string | null>(null); // null = this week (API decides)
  const [agenda, setAgenda] = useState<Agenda | null>(null);
  const [elegido, setElegido] = useState<number | null>(null);

  useEffect(() => {
    api
      .GET("/admin/agenda", { params: { query: semana ? { semana } : {} } })
      .then(({ data }) => data && setAgenda(data));
  }, [semana]);

  if (!agenda) return <p className="text-slate-500">Cargando agenda…</p>;
  const profesional =
    agenda.profesionales.find((p) => p.id === elegido) ?? agenda.profesionales[0];

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">
          Semana del {agenda.desde.slice(8)}/{agenda.desde.slice(5, 7)} al {agenda.hasta.slice(8)}/
          {agenda.hasta.slice(5, 7)}
        </h1>
        <div className="flex gap-1">
          <button
            onClick={() => setSemana(moverSemana(agenda.desde, -1))}
            className="rounded-md border border-slate-300 bg-white px-3 py-1 text-sm"
          >
            ← Anterior
          </button>
          <button
            onClick={() => setSemana(null)}
            className="rounded-md border border-slate-300 bg-white px-3 py-1 text-sm"
          >
            Hoy
          </button>
          <button
            onClick={() => setSemana(moverSemana(agenda.desde, 1))}
            className="rounded-md border border-slate-300 bg-white px-3 py-1 text-sm"
          >
            Siguiente →
          </button>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap gap-2" role="tablist">
        {agenda.profesionales.map((p) => (
          <button
            key={p.id}
            role="tab"
            aria-selected={p.id === profesional?.id}
            onClick={() => setElegido(p.id)}
            className={
              "rounded-full px-3 py-1 text-sm " +
              (p.id === profesional?.id
                ? "bg-marca text-white"
                : "border border-slate-300 bg-white text-slate-700")
            }
          >
            {p.nombre} <span className="opacity-70">({p.reservas.filter((r) => r.estado !== "cancelada").length})</span>
          </button>
        ))}
      </div>
      <p className="mt-2 text-xs text-slate-500">
        En blanco, el horario de atención. Verde: reservada por el agente · azul: otro origen ·
        tachada: cancelada.
      </p>

      <div className="mt-3">
        {profesional ? (
          <Semana profesional={profesional} desde={agenda.desde} />
        ) : (
          <p>No hay profesionales activos.</p>
        )}
      </div>
    </>
  );
}
