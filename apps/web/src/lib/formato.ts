const ZONA = "America/Santiago";

export const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];

/** "jue 10 dic, 16:00" in Santiago time, whatever the browser's timezone. */
export function fechaHora(iso: string): string {
  return new Intl.DateTimeFormat("es-CL", {
    timeZone: ZONA,
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(iso));
}

export function hora(iso: string): string {
  return new Intl.DateTimeFormat("es-CL", {
    timeZone: ZONA,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(iso));
}

/** Minutes since local midnight in Santiago: where a booking goes in the weekly grid. */
export function minutosDelDia(iso: string): number {
  const partes = new Intl.DateTimeFormat("en-GB", {
    timeZone: ZONA,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(new Date(iso));
  const valor = (tipo: string) => Number(partes.find((p) => p.type === tipo)?.value ?? 0);
  return (valor("hour") % 24) * 60 + valor("minute");
}

/** Day of the week in Santiago, 0 = Monday (same convention as the API). */
export function diaSemana(iso: string): number {
  const nombre = new Intl.DateTimeFormat("en-US", { timeZone: ZONA, weekday: "short" }).format(
    new Date(iso),
  );
  return ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(nombre);
}

export function aMinutos(hhmm: string): number {
  const [h = "0", m = "0"] = hhmm.split(":");
  return Number(h) * 60 + Number(m);
}

/** 0.873 -> "87%". null means "no data", which is not 0%. */
export function porcentaje(valor: number | null | undefined): string {
  return valor == null ? "—" : `${Math.round(valor * 100)}%`;
}

/** Unknown cost stays unknown: null -> "desconocido", never "$0". */
export function usd(valor: string | null | undefined): string {
  if (valor == null) return "desconocido";
  const n = Number(valor);
  return n < 0.01 && n > 0 ? `US$ ${n.toFixed(4)}` : `US$ ${n.toFixed(2)}`;
}

export function ms(valor: number | null | undefined): string {
  if (valor == null) return "—";
  return valor >= 1000 ? `${(valor / 1000).toFixed(1)} s` : `${valor} ms`;
}

/** A calendar date (YYYY-MM-DD) plus `dias`. Noon UTC avoids any timezone edge. */
export function sumarDias(fecha: string, dias: number): string {
  const d = new Date(`${fecha}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + dias);
  return d.toISOString().slice(0, 10);
}

/** Monday of the week (YYYY-MM-DD) shifted by `semanas`. */
export function moverSemana(lunes: string, semanas: number): string {
  return sumarDias(lunes, 7 * semanas);
}

// What the customer sees while a tool runs.
const ETIQUETAS: Record<string, string> = {
  buscar_servicios: "revisando los servicios",
  listar_profesionales: "revisando el equipo",
  consultar_disponibilidad: "consultando disponibilidad",
  crear_reserva: "preparando tu reserva",
  reprogramar_reserva: "revisando el cambio de hora",
  cancelar_reserva: "revisando la cancelación",
  buscar_reservas_cliente: "buscando tus reservas",
  responder_faq: "buscando en la información del local",
  escalar_a_humano: "avisando al equipo",
};

export function etiquetaHerramienta(nombre: string): string {
  return ETIQUETAS[nombre] ?? "trabajando en tu solicitud";
}
