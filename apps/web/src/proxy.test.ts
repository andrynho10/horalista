import { describe, expect, it } from "vitest";

import { cabecerasHaciaApi, HEADER_IP, HEADER_SECRETO } from "./proxy";

describe("cabecerasHaciaApi", () => {
  it("adds the visitor's IP and the secret when the secret is configured", () => {
    const salida = cabecerasHaciaApi(
      new Headers({ "x-forwarded-for": "200.1.2.3, 10.0.0.1" }),
      "secreto",
    );

    expect(salida.get(HEADER_IP)).toBe("200.1.2.3");
    expect(salida.get(HEADER_SECRETO)).toBe("secreto");
  });

  it("drops headers a visitor tries to forge", () => {
    const salida = cabecerasHaciaApi(
      new Headers({ [HEADER_SECRETO]: "adivinado", [HEADER_IP]: "1.1.1.1" }),
      undefined,
    );

    expect(salida.has(HEADER_SECRETO)).toBe(false);
    expect(salida.has(HEADER_IP)).toBe(false);
  });
});
