"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";

import { api, mensajeError, type Esquemas } from "@/lib/api";
import { etiquetaHerramienta } from "@/lib/formato";
import { enviarMensaje, ErrorHttp } from "@/lib/sse";

type Negocio = Esquemas["NegocioPublico"];
type Burbuja = { rol: "usuario" | "asistente"; texto: string };

// One conversation per business per browser: reloading the page keeps the history.
const claveConversacion = (slug: string) => `horalista:conversacion:${slug}`;

function leerGuardada(slug: string): string | null {
  try {
    return localStorage.getItem(claveConversacion(slug));
  } catch {
    return null; // private mode or storage blocked: a new conversation each time
  }
}

function guardar(slug: string, id: string | null) {
  try {
    if (id) localStorage.setItem(claveConversacion(slug), id);
    else localStorage.removeItem(claveConversacion(slug));
  } catch {
    // ignore: the chat still works, it just won't survive a reload
  }
}

function textoDe(fallo: unknown, porDefecto: string): string {
  return fallo instanceof Error ? fallo.message : porDefecto;
}

function mensajeFallo(fallo: unknown): string {
  if (fallo instanceof ErrorHttp && fallo.status === 404)
    // The demo data was reset and this conversation no longer exists.
    return "Esta conversación ya no existe. Toca «Nueva conversación» para empezar otra.";
  if (fallo instanceof ErrorHttp && fallo.status === 429)
    return "La demo pública llegó a su límite de mensajes por hoy. Vuelve mañana, o corre el proyecto en tu computador.";
  return "No pude enviar tu mensaje. Revisa tu conexión e inténtalo de nuevo.";
}

export function Chat({ slug }: { slug: string }) {
  const [negocio, setNegocio] = useState<Negocio | null>(null);
  const [noExiste, setNoExiste] = useState(false);
  const [conversacionId, setConversacionId] = useState<string | null>(null);
  const [mensajes, setMensajes] = useState<Burbuja[]>([]);
  const [texto, setTexto] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [estado, setEstado] = useState<string | null>(null); // "escribiendo…" and tool labels
  const [error, setError] = useState<string | null>(null);
  const finRef = useRef<HTMLDivElement>(null);

  const nuevaConversacion = useCallback(async () => {
    const { data, error } = await api.POST("/negocios/{slug}/conversaciones", {
      params: { path: { slug } },
    });
    // The API's message, e.g. the public demo's daily limit.
    if (!data) throw new Error(mensajeError(error, "No se pudo iniciar la conversación."));
    guardar(slug, data.id);
    setConversacionId(data.id);
    setMensajes([]);
    return data.id;
  }, [slug]);

  useEffect(() => {
    let vigente = true;
    (async () => {
      const respuesta = await api.GET("/negocios/{slug}", { params: { path: { slug } } });
      if (!vigente) return;
      if (!respuesta.data) {
        setNoExiste(true);
        return;
      }
      setNegocio(respuesta.data);
      const guardada = leerGuardada(slug);
      if (guardada) {
        const historial = await api.GET("/conversaciones/{conversacion_id}/mensajes", {
          params: { path: { conversacion_id: guardada } },
        });
        if (!vigente) return;
        if (historial.data) {
          setConversacionId(guardada);
          setMensajes(
            historial.data.map((m) => ({
              rol: m.rol === "usuario" ? "usuario" : "asistente",
              texto: m.texto,
            })),
          );
          return;
        }
      }
      await nuevaConversacion();
    })().catch((fallo: unknown) => {
      if (vigente) setError(textoDe(fallo, "No pude conectarme con el servidor."));
    });
    return () => {
      vigente = false;
    };
  }, [slug, nuevaConversacion]);

  useEffect(() => {
    finRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [mensajes, estado]);

  async function enviar(evento: React.FormEvent) {
    evento.preventDefault();
    const contenido = texto.trim();
    if (!contenido || enviando || !conversacionId) return;
    setTexto("");
    setError(null);
    setEnviando(true);
    setEstado("escribiendo…");
    setMensajes((previos) => [...previos, { rol: "usuario", texto: contenido }]);
    try {
      for await (const e of enviarMensaje(conversacionId, contenido)) {
        // Tools take milliseconds and a "pensando" event follows at once, so replacing the label
        // on "pensando" made it flash unreadably. The last tool's label stays until the reply.
        if (e.tipo === "herramienta_inicio") setEstado(`${etiquetaHerramienta(e.datos.nombre)}…`);
        else if (e.tipo === "mensaje")
          setMensajes((previos) => [...previos, { rol: "asistente", texto: e.datos.texto }]);
        else if (e.tipo === "error") setError(e.datos.mensaje);
      }
    } catch (fallo) {
      setError(mensajeFallo(fallo));
    } finally {
      setEnviando(false);
      setEstado(null);
    }
  }

  async function reiniciar() {
    setError(null);
    await nuevaConversacion().catch((fallo: unknown) =>
      setError(textoDe(fallo, "No se pudo iniciar la conversación.")),
    );
  }

  if (noExiste) {
    return (
      <main className="mx-auto max-w-xl px-4 py-12">
        <p>No encontramos ese negocio.</p>
        <Link href="/" className="text-marca underline">
          Volver al inicio
        </Link>
      </main>
    );
  }

  return (
    <main className="mx-auto flex h-dvh max-w-2xl flex-col bg-white sm:border-x sm:border-slate-200">
      <header className="flex items-center gap-3 border-b border-slate-200 bg-marca px-4 py-3 text-white">
        <div className="grid size-10 place-items-center rounded-full bg-white/20 font-semibold">
          {negocio?.nombre.charAt(0) ?? "·"}
        </div>
        <div className="min-w-0 flex-1">
          <h1 className="truncate font-medium">{negocio?.nombre ?? "Cargando…"}</h1>
          <p className="truncate text-xs text-white/80" aria-live="polite">
            {estado ?? (negocio ? `${negocio.direccion}, ${negocio.comuna}` : "")}
          </p>
        </div>
        <button
          type="button"
          onClick={reiniciar}
          className="rounded-md px-2 py-1 text-xs text-white/90 hover:bg-white/15"
        >
          Nueva conversación
        </button>
      </header>

      <section className="flex-1 space-y-3 overflow-y-auto bg-slate-50 px-4 py-4">
        {mensajes.length === 0 && negocio && (
          <p className="mx-auto max-w-sm rounded-lg bg-white px-3 py-2 text-center text-sm text-slate-500 shadow-sm">
            Escribe para reservar, cambiar o cancelar una hora, o pregunta lo que necesites saber.
            Datos de demostración: usa un celular ficticio como +56900000050.
          </p>
        )}
        {mensajes.map((m, i) => (
          <div key={i} className={m.rol === "usuario" ? "flex justify-end" : "flex justify-start"}>
            <div
              className={
                "burbuja max-w-[85%] rounded-2xl px-3 py-2 text-[15px] leading-snug shadow-sm " +
                (m.rol === "usuario"
                  ? "rounded-br-sm bg-marca text-white"
                  : "rounded-bl-sm bg-white text-slate-900")
              }
            >
              {m.rol === "asistente" ? (
                // react-markdown does not render raw HTML: model output cannot inject markup.
                <ReactMarkdown>{m.texto}</ReactMarkdown>
              ) : (
                <p className="whitespace-pre-wrap">{m.texto}</p>
              )}
            </div>
          </div>
        ))}
        {estado && (
          <div className="flex justify-start" aria-hidden>
            <div className="rounded-2xl rounded-bl-sm bg-white px-3 py-2 text-sm text-slate-500 shadow-sm">
              <span className="inline-flex gap-1 align-middle">
                <span className="size-1.5 animate-bounce rounded-full bg-slate-400 [animation-delay:-0.3s]" />
                <span className="size-1.5 animate-bounce rounded-full bg-slate-400 [animation-delay:-0.15s]" />
                <span className="size-1.5 animate-bounce rounded-full bg-slate-400" />
              </span>{" "}
              {estado}
            </div>
          </div>
        )}
        {error && (
          <p role="alert" className="text-center text-sm text-red-700">
            {error}
          </p>
        )}
        <div ref={finRef} />
      </section>

      <form onSubmit={enviar} className="flex gap-2 border-t border-slate-200 bg-white p-3">
        <label htmlFor="mensaje" className="sr-only">
          Mensaje
        </label>
        <input
          id="mensaje"
          value={texto}
          onChange={(e) => setTexto(e.target.value)}
          placeholder="Escribe un mensaje"
          maxLength={1000}
          autoComplete="off"
          className="min-w-0 flex-1 rounded-full border border-slate-300 px-4 py-2 outline-none focus:border-marca"
        />
        <button
          type="submit"
          disabled={enviando || !texto.trim() || !conversacionId}
          className="rounded-full bg-marca px-4 py-2 font-medium text-white disabled:opacity-40"
        >
          Enviar
        </button>
      </form>
    </main>
  );
}
