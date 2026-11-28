"""Split a Markdown document into sections. Pure functions, no IO.

Strategy: one chunk per `## ` section. Business documents are written as short sections
("Cancelaciones", "Formas de pago"), so a section is already one self-contained answer, and its
heading doubles as the citation. Sizes in characters, not tokens: close enough for short texts
and it needs no tokenizer.
"""

from dataclasses import dataclass

# A section longer than this is split by paragraphs. Long chunks dilute the embedding (many
# topics averaged into one vector) and waste prompt tokens.
MAX_CARACTERES = 1200


@dataclass(frozen=True)
class Seccion:
    titulo: str
    texto: str

    @property
    def para_indexar(self) -> str:
        """Heading + body: in a FAQ the heading is the question, the best match for a query."""
        return f"{self.titulo}\n{self.texto}" if self.titulo else self.texto


@dataclass(frozen=True)
class DocumentoMarkdown:
    titulo: str
    secciones: list[Seccion]


def fragmentar_markdown(markdown: str, titulo_por_defecto: str = "") -> DocumentoMarkdown:
    titulo = titulo_por_defecto
    secciones: list[Seccion] = []
    actual: str | None = None  # heading of the section being read; None = before any `## `
    lineas: list[str] = []

    def cerrar() -> None:
        texto = "\n".join(lineas).strip()
        if texto:
            secciones.extend(_partir(Seccion(actual if actual is not None else titulo, texto)))
        lineas.clear()

    for linea in markdown.splitlines():
        if linea.startswith("# "):
            titulo = linea[2:].strip()
        elif linea.startswith("## "):
            cerrar()
            actual = linea[3:].strip()
        else:
            lineas.append(linea)
    cerrar()
    return DocumentoMarkdown(titulo=titulo, secciones=secciones)


def _partir(seccion: Seccion) -> list[Seccion]:
    """Split by blank-line paragraphs, packing them up to MAX_CARACTERES. A single paragraph
    longer than the limit is kept whole: cutting mid-sentence would hurt more than a big chunk."""
    if len(seccion.texto) <= MAX_CARACTERES:
        return [seccion]
    partes: list[str] = []
    actual = ""
    for parrafo in (p.strip() for p in seccion.texto.split("\n\n")):
        if not parrafo:
            continue
        if actual and len(actual) + len(parrafo) + 2 > MAX_CARACTERES:
            partes.append(actual)
            actual = parrafo
        else:
            actual = f"{actual}\n\n{parrafo}" if actual else parrafo
    if actual:
        partes.append(actual)
    return [Seccion(seccion.titulo, parte) for parte in partes]
