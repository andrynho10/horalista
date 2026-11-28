"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, type Esquemas } from "@/lib/api";

const SECCIONES = [
  { href: "/admin", nombre: "Métricas" },
  { href: "/admin/agenda", nombre: "Agenda" },
  { href: "/admin/conversaciones", nombre: "Conversaciones" },
  { href: "/admin/acciones", nombre: "Por aprobar" },
];

// Shows the panel only to a logged-in administrator. This is a convenience for the UI; the
// real check is in the API, which answers 401 to every admin request without a valid cookie.
export default function PanelLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const ruta = usePathname();
  const [admin, setAdmin] = useState<Esquemas["AdminOut"] | null>(null);

  useEffect(() => {
    api.GET("/admin/yo").then(({ data }) => {
      if (data) setAdmin(data);
      else router.replace("/admin/login");
    });
  }, [router]);

  async function salir() {
    await api.POST("/admin/logout");
    router.replace("/admin/login");
  }

  if (!admin) return <p className="p-8 text-slate-500">Cargando…</p>;

  return (
    <div className="min-h-dvh">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <span className="font-semibold">{admin.negocio.nombre}</span>
          <nav className="flex flex-wrap gap-1 text-sm">
            {SECCIONES.map((s) => {
              const activa = s.href === "/admin" ? ruta === s.href : ruta.startsWith(s.href);
              return (
                <Link
                  key={s.href}
                  href={s.href}
                  className={
                    "rounded-md px-3 py-1.5 " +
                    (activa ? "bg-marca text-white" : "text-slate-600 hover:bg-slate-100")
                  }
                >
                  {s.nombre}
                </Link>
              );
            })}
          </nav>
          <span className="ml-auto text-sm text-slate-500">{admin.usuario}</span>
          <button onClick={salir} className="text-sm text-slate-600 underline">
            Salir
          </button>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
    </div>
  );
}
