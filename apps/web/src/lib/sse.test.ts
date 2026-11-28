import { describe, expect, it } from "vitest";

import { LectorSSE, parsearFrame } from "./sse";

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
