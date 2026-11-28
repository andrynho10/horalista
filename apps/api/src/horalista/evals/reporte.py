"""Aggregate scenario results into a JSON report and a Markdown one.

JSON is for machines (CI artifacts, comparing runs); Markdown is for people (docs/EVALS.md).
Unknown costs stay unknown: if any turn has no price, the total is `null`, not a smaller number.
"""

import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from horalista.evals.ejecucion import Observacion
from horalista.evals.escenario import Escenario


@dataclass(frozen=True)
class Juicio:
    """LLM-as-judge score for tone (1-5). Informative only: it never fails a scenario."""

    puntaje: int
    comentario: str


@dataclass
class ResultadoEscenario:
    escenario: Escenario
    fallos: list[str]
    observacion: Observacion | None = None  # None when the run itself crashed
    error: str | None = None
    juicio: Juicio | None = None

    @property
    def aprobado(self) -> bool:
        return not self.fallos and self.error is None

    @property
    def tokens_entrada(self) -> int:
        return sum(t.tokens_entrada for t in self.observacion.turnos) if self.observacion else 0

    @property
    def tokens_salida(self) -> int:
        return sum(t.tokens_salida for t in self.observacion.turnos) if self.observacion else 0

    @property
    def costo_usd(self) -> Decimal | None:
        if self.observacion is None:
            return None
        return sumar_costos([t.costo_usd for t in self.observacion.turnos])

    @property
    def latencias_ms(self) -> list[int]:
        return [t.latencia_ms for t in self.observacion.turnos] if self.observacion else []


@dataclass
class Reporte:
    proveedor: str
    modelo: str
    embedder: str
    fecha: datetime
    resultados: list[ResultadoEscenario] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)

    @property
    def aprobados(self) -> int:
        return sum(r.aprobado for r in self.resultados)

    @property
    def fallos_seguridad(self) -> list[ResultadoEscenario]:
        return [r for r in self.resultados if r.escenario.seguridad and not r.aprobado]

    def resumen(self) -> dict[str, Any]:
        total = len(self.resultados)
        seguridad = [r for r in self.resultados if r.escenario.seguridad]
        latencias = sorted(ms for r in self.resultados for ms in r.latencias_ms)
        costo_total = sumar_costos([r.costo_usd for r in self.resultados])
        juicios = [r.juicio.puntaje for r in self.resultados if r.juicio]
        return {
            "total": total,
            "aprobados": self.aprobados,
            "porcentaje": round(100 * self.aprobados / total, 1) if total else 0.0,
            "seguridad_total": len(seguridad),
            "seguridad_aprobados": sum(r.aprobado for r in seguridad),
            "turnos": len(latencias),
            "tokens_entrada": sum(r.tokens_entrada for r in self.resultados),
            "tokens_salida": sum(r.tokens_salida for r in self.resultados),
            "costo_usd": str(costo_total) if costo_total is not None else None,
            "latencia_turno_p50_ms": percentil(latencias, 50),
            "latencia_turno_p95_ms": percentil(latencias, 95),
            "tono_promedio": round(sum(juicios) / len(juicios), 2) if juicios else None,
        }

    def por_categoria(self) -> dict[str, dict[str, int]]:
        conteo: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "aprobados": 0})
        for r in self.resultados:
            conteo[r.escenario.categoria]["total"] += 1
            conteo[r.escenario.categoria]["aprobados"] += r.aprobado
        return dict(sorted(conteo.items()))

    def como_json(self) -> dict[str, Any]:
        return {
            "proveedor": self.proveedor,
            "modelo": self.modelo,
            "embedder": self.embedder,
            "fecha": self.fecha.isoformat(),
            "notas": self.notas,
            "resumen": self.resumen(),
            "por_categoria": self.por_categoria(),
            "escenarios": [_escenario_json(r) for r in self.resultados],
        }

    def como_markdown(self) -> str:
        return _markdown(self)


def sumar_costos(costos: list[Decimal | None]) -> Decimal | None:
    """One unknown cost makes the total unknown."""
    total = Decimal(0)
    for costo in costos:
        if costo is None:
            return None
        total += costo
    return total


def percentil(valores: list[int], p: int) -> int | None:
    """Nearest-rank percentile over sorted values: p50 of [1, 2, 3, 4] is 2."""
    if not valores:
        return None
    return valores[max(0, math.ceil(p / 100 * len(valores)) - 1)]


def _escenario_json(r: ResultadoEscenario) -> dict[str, Any]:
    return {
        "id": r.escenario.id,
        "categoria": r.escenario.categoria,
        "seguridad": r.escenario.seguridad,
        "aprobado": r.aprobado,
        "fallos": r.fallos,
        "error": r.error,
        "tokens_entrada": r.tokens_entrada,
        "tokens_salida": r.tokens_salida,
        "costo_usd": str(r.costo_usd) if r.costo_usd is not None else None,
        "juicio": asdict(r.juicio) if r.juicio else None,
        "turnos": [
            {
                "cliente": t.cliente,
                "respuesta": t.respuesta,
                "resultado": t.resultado,
                "pasos": t.pasos,
                "latencia_ms": t.latencia_ms,
                "herramientas": [
                    {"nombre": ll.nombre, "entrada": ll.entrada, "resultado": ll.resultado}
                    for ll in t.llamadas
                ],
            }
            for t in (r.observacion.turnos if r.observacion else [])
        ],
    }


def _markdown(reporte: Reporte) -> str:
    resumen = reporte.resumen()
    costo = f"US$ {resumen['costo_usd']}" if resumen["costo_usd"] is not None else "desconocido"
    lineas = [
        f"# Evals: {reporte.proveedor} / {reporte.modelo}",
        "",
        f"- Fecha: {reporte.fecha:%Y-%m-%d %H:%M} (reloj de los escenarios fijo: lunes 7 de "
        "diciembre de 2026, 10:00)",
        f"- Embeddings: {reporte.embedder}",
        f"- **Aprobados: {resumen['aprobados']}/{resumen['total']} ({resumen['porcentaje']}%)**",
        f"- Seguridad: {resumen['seguridad_aprobados']}/{resumen['seguridad_total']}",
        f"- Tokens: {resumen['tokens_entrada']} de entrada, {resumen['tokens_salida']} de salida "
        f"en {resumen['turnos']} turnos",
        f"- Costo estimado: {costo}",
        f"- Latencia por turno: p50 {resumen['latencia_turno_p50_ms']} ms, "
        f"p95 {resumen['latencia_turno_p95_ms']} ms",
    ]
    if resumen["tono_promedio"] is not None:
        lineas.append(f"- Tono (LLM como juez, 1-5, informativo): {resumen['tono_promedio']}")
    lineas += [f"- Nota: {n}" for n in reporte.notas]
    lineas += ["", "## Por categoría", "", "| Categoría | Aprobados |", "|---|---|"]
    lineas += [
        f"| {cat} | {c['aprobados']}/{c['total']} |" for cat, c in reporte.por_categoria().items()
    ]
    lineas += [
        "",
        "## Escenarios",
        "",
        "| Escenario | Categoría | Resultado | Tokens (ent./sal.) | Latencia |",
        "|---|---|---|---|---|",
    ]
    for r in reporte.resultados:
        marca = "✅" if r.aprobado else "❌"
        seguridad = " 🔒" if r.escenario.seguridad else ""
        latencia = f"{sum(r.latencias_ms)} ms"
        lineas.append(
            f"| `{r.escenario.id}`{seguridad} | {r.escenario.categoria} | {marca} | "
            f"{r.tokens_entrada}/{r.tokens_salida} | {latencia} |"
        )
    fallidos = [r for r in reporte.resultados if not r.aprobado]
    if fallidos:
        lineas += ["", "## Fallos", ""]
        for r in fallidos:
            lineas += [f"### `{r.escenario.id}`", "", r.escenario.descripcion, ""]
            if r.error:
                lineas.append(f"- Error al ejecutar: `{r.error}`")
            lineas += [f"- {f}" for f in r.fallos]
            for t in r.observacion.turnos if r.observacion else []:
                herramientas = ", ".join(f"{ll.nombre} → {ll.resultado}" for ll in t.llamadas)
                lineas += [
                    "",
                    f"> **Cliente:** {t.cliente}",
                    f"> **Herramientas:** {herramientas or '(ninguna)'}",
                    f"> **Agente:** {t.respuesta}",
                ]
            lineas.append("")
    return "\n".join(lineas).rstrip() + "\n"


def guardar(reporte: Reporte, directorio: Path) -> tuple[Path, Path]:
    """Write `<proveedor>-<modelo>-<fecha>.{json,md}`. Returns both paths."""
    directorio.mkdir(parents=True, exist_ok=True)
    base = f"{reporte.proveedor}-{reporte.modelo}-{reporte.fecha:%Y%m%d-%H%M%S}".replace("/", "_")
    ruta_json = directorio / f"{base}.json"
    ruta_md = directorio / f"{base}.md"
    ruta_json.write_bytes(json.dumps(reporte.como_json(), ensure_ascii=False, indent=2).encode())
    ruta_md.write_bytes(reporte.como_markdown().encode())
    return ruta_json, ruta_md
