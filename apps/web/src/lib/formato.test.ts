import { describe, expect, it } from "vitest";

import {
  aMinutos,
  diaSemana,
  etiquetaHerramienta,
  hora,
  minutosDelDia,
  moverSemana,
  ms,
  porcentaje,
  sumarDias,
  usd,
} from "./formato";

describe("dates in Santiago time", () => {
  // 19:00 UTC on Thursday 10 December 2026 is 16:00 in Santiago (summer time, UTC-3).
  const iso = "2026-12-10T19:00:00Z";

  it("shows the local time whatever the machine's timezone", () => {
    expect(hora(iso)).toBe("16:00");
    expect(minutosDelDia(iso)).toBe(16 * 60);
    expect(diaSemana(iso)).toBe(3); // Thursday, 0 = Monday
  });

  it("moves whole weeks", () => {
    expect(moverSemana("2026-12-07", 1)).toBe("2026-12-14");
    expect(moverSemana("2026-12-07", -1)).toBe("2026-11-30");
    expect(sumarDias("2026-12-28", 5)).toBe("2027-01-02");
  });

  it("parses HH:MM", () => {
    expect(aMinutos("10:30")).toBe(630);
  });
});

describe("numbers", () => {
  it("keeps 'no data' apart from zero", () => {
    expect(porcentaje(null)).toBe("—");
    expect(porcentaje(0)).toBe("0%");
    expect(porcentaje(0.873)).toBe("87%");
    expect(usd(null)).toBe("desconocido");
    expect(usd("0.000000")).toBe("US$ 0.00");
    expect(usd("0.001200")).toBe("US$ 0.0012");
    expect(ms(null)).toBe("—");
    expect(ms(2242)).toBe("2.2 s");
    expect(ms(80)).toBe("80 ms");
  });
});

describe("tool labels", () => {
  it("translates known tools and falls back for new ones", () => {
    expect(etiquetaHerramienta("consultar_disponibilidad")).toBe("consultando disponibilidad");
    expect(etiquetaHerramienta("ver_negocio")).toBe("trabajando en tu solicitud");
  });
});
