// Server-Sent Events over fetch(). EventSource only does GET, and sending a message is a POST,
// so the body is read as a stream and split into frames by hand.
// A frame is `event: <name>\ndata: <json>\n\n` (see apps/api/src/horalista/api/conversaciones.py).

export type EventoAgente =
  | { tipo: "turno_inicio"; datos: { turno: number } }
  | { tipo: "pensando"; datos: { paso: number } }
  | { tipo: "herramienta_inicio"; datos: { nombre: string; paso: number } }
  | {
      tipo: "herramienta_fin";
      datos: { nombre: string; resultado: string; latencia_ms: number };
    }
  | { tipo: "mensaje"; datos: { texto: string } }
  | { tipo: "fin"; datos: Record<string, unknown> }
  | { tipo: "error"; datos: { mensaje: string } };

/** Parses frames as chunks arrive. A chunk may end in the middle of a frame (or a character). */
export class LectorSSE {
  private pendiente = "";

  agregar(trozo: string): EventoAgente[] {
    this.pendiente += trozo.replaceAll("\r\n", "\n");
    const eventos: EventoAgente[] = [];
    let fin = this.pendiente.indexOf("\n\n");
    while (fin !== -1) {
      const evento = parsearFrame(this.pendiente.slice(0, fin));
      if (evento) eventos.push(evento);
      this.pendiente = this.pendiente.slice(fin + 2);
      fin = this.pendiente.indexOf("\n\n");
    }
    return eventos;
  }
}

export function parsearFrame(frame: string): EventoAgente | null {
  let tipo = "";
  const datos: string[] = [];
  for (const linea of frame.split("\n")) {
    if (linea.startsWith("event:")) tipo = linea.slice(6).trim();
    else if (linea.startsWith("data:")) datos.push(linea.slice(5).trimStart());
  }
  if (!tipo || datos.length === 0) return null;
  try {
    return { tipo, datos: JSON.parse(datos.join("\n")) } as EventoAgente;
  } catch {
    return null;
  }
}

/** The server answered with an error status before streaming (e.g. 404: conversation gone). */
export class ErrorHttp extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

/** POST a message and yield the agent's events as they arrive. */
export async function* enviarMensaje(
  conversacionId: string,
  texto: string,
  signal?: AbortSignal,
): AsyncGenerator<EventoAgente> {
  const respuesta = await fetch(`/api/conversaciones/${conversacionId}/mensajes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ texto }),
    signal,
  });
  if (!respuesta.ok || !respuesta.body) {
    throw new ErrorHttp(respuesta.status);
  }
  const lector = new LectorSSE();
  const decoder = new TextDecoder(); // stream: true keeps multi-byte characters (ñ, á) intact
  const reader = respuesta.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    yield* lector.agregar(decoder.decode(value, { stream: true }));
  }
  yield* lector.agregar(decoder.decode() + "\n\n");
}
