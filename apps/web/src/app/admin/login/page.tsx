"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, mensajeError } from "@/lib/api";

export default function Login() {
  const router = useRouter();
  const [usuario, setUsuario] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);

  async function entrar(evento: React.FormEvent) {
    evento.preventDefault();
    setCargando(true);
    setError(null);
    // The API answers with an httpOnly cookie: this code never sees the session token.
    const { error: fallo } = await api.POST("/admin/login", { body: { usuario, password } });
    setCargando(false);
    if (fallo) {
      setError(mensajeError(fallo, "No se pudo iniciar sesión."));
      return;
    }
    router.replace("/admin");
  }

  return (
    <main className="mx-auto mt-24 max-w-sm px-4">
      <h1 className="text-2xl font-semibold">Panel del negocio</h1>
      <p className="mt-1 text-sm text-slate-500">
        Demo: <code>donpepe</code> o <code>kineandes</code>, contraseña <code>demo1234</code>.
      </p>
      <form onSubmit={entrar} className="mt-6 space-y-4">
        <label className="block" htmlFor="usuario">
          <span className="text-sm font-medium">Usuario</span>
          <input
            id="usuario"
            value={usuario}
            onChange={(e) => setUsuario(e.target.value)}
            autoComplete="username"
            required
            className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2"
          />
        </label>
        <label className="block" htmlFor="password">
          <span className="text-sm font-medium">Contraseña</span>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
            className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2"
          />
        </label>
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={cargando}
          className="w-full rounded-md bg-marca py-2 font-medium text-white disabled:opacity-50"
        >
          {cargando ? "Entrando…" : "Entrar"}
        </button>
      </form>
    </main>
  );
}
