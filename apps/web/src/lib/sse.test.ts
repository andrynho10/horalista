import { afterEach, describe, expect, it, vi } from "vitest";

import { enviarMensaje, ErrorHttp, LectorSSE, parsearFrame } from "./sse";

describe("LectorSSE", () => {
  it("parses whole frames", () => {
    const lector = new LectorSSE();

    const eventos = lector.agregar(
      'event: pensando\ndata: {"paso": 1}\n\nevent: mensaje\ndata: {"texto": "Hola"}\n\n',
    );

    expect(eventos).toEqual([
      { tipo: "pensando", datos: { paso: 1 } },
      { tipo: "mensaje", datos: { texto: "Hola" } },
    ]);
  });

  it("keeps a frame split across chunks until it is complete", () => {
    const lector = new LectorSSE();

    expect(lector.agregar('event: mensaje\ndata: {"texto": "Qued')).toEqual([]);
    expect(lector.agregar('ó listo"}\n')).toEqual([]);
    expect(lector.agregar("\n")).toEqual([{ tipo: "mensaje", datos: { texto: "Quedó listo" } }]);
  });

  it("accepts CRLF line endings", () => {
    const lector = new LectorSSE();

    expect(lector.agregar('event: fin\r\ndata: {}\r\n\r\n')).toEqual([{ tipo: "fin", datos: {} }]);
  });
});

describe("parsearFrame", () => {
  it("ignores frames without event or with invalid JSON", () => {
    expect(parsearFrame('data: {"a": 1}')).toBeNull();
    expect(parsearFrame("event: x\ndata: {no json")).toBeNull();
    expect(parsearFrame(": comentario")).toBeNull();
  });
});

describe("enviarMensaje", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("rejects with the HTTP status so the chat can explain a missing conversation", async () => {
    vi.stubGlobal("fetch", async () => new Response("{}", { status: 404 }));
    const eventos = enviarMensaje("no-existe", "hola");
    await expect(eventos.next()).rejects.toEqual(new ErrorHttp(404));
    await expect(enviarMensaje("x", "y").next()).rejects.toHaveProperty("status", 404);
  });
});
