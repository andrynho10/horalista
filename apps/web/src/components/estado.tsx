// Small coloured labels for states and tool results, shared by the admin pages.

const COLORES: Record<string, string> = {
  activa: "bg-teal-100 text-teal-900",
  escalada: "bg-amber-100 text-amber-900",
  cerrada: "bg-slate-200 text-slate-700",
  completado: "bg-teal-100 text-teal-900",
  ok: "bg-teal-100 text-teal-900",
  requiere_confirmacion: "bg-sky-100 text-sky-900",
  propuesta: "bg-amber-100 text-amber-900",
  pendiente: "bg-amber-100 text-amber-900",
  aprobada: "bg-teal-100 text-teal-900",
  rechazada: "bg-slate-200 text-slate-700",
  bloqueada: "bg-red-100 text-red-800",
  error_validacion: "bg-orange-100 text-orange-900",
  error_interno: "bg-red-200 text-red-900",
};

export function Estado({ valor }: { valor: string }) {
  const color = COLORES[valor] ?? "bg-orange-100 text-orange-900"; // limits, timeouts, errors
  return (
    <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${color}`}>
      {valor.replaceAll("_", " ")}
    </span>
  );
}
