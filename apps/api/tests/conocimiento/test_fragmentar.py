"""Markdown chunking: one chunk per `## ` section, long sections split by paragraphs."""

from horalista.conocimiento.fragmentar import MAX_CARACTERES, Seccion, fragmentar_markdown


def test_one_chunk_per_section_with_document_title() -> None:
    doc = fragmentar_markdown("# Políticas\n\n## Pagos\nEfectivo.\n\n## Atrasos\n10 minutos.\n")

    assert doc.titulo == "Políticas"
    assert doc.secciones == [Seccion("Pagos", "Efectivo."), Seccion("Atrasos", "10 minutos.")]


def test_text_before_the_first_section_is_kept_under_the_document_title() -> None:
    doc = fragmentar_markdown("# FAQ\nIntro general.\n## P1\nR1")

    assert doc.secciones == [Seccion("FAQ", "Intro general."), Seccion("P1", "R1")]


def test_default_title_and_empty_sections_are_skipped() -> None:
    doc = fragmentar_markdown("## Vacía\n\n## Llena\nTexto", titulo_por_defecto="faq")

    assert doc.titulo == "faq"
    assert doc.secciones == [Seccion("Llena", "Texto")]


def test_heading_is_indexed_with_the_body() -> None:
    # In a FAQ the heading is the question: the text most similar to what customers ask.
    assert Seccion("¿Tienen estacionamiento?", "No.").para_indexar == (
        "¿Tienen estacionamiento?\nNo."
    )
    assert Seccion("", "Solo texto").para_indexar == "Solo texto"


def test_long_section_is_split_by_paragraphs_keeping_the_heading() -> None:
    parrafo = "x" * (MAX_CARACTERES // 2 - 10)  # two fit in one chunk, the third does not
    doc = fragmentar_markdown("## Larga\n" + "\n\n".join([parrafo] * 3))

    assert [s.titulo for s in doc.secciones] == ["Larga", "Larga"]
    assert all(len(s.texto) <= MAX_CARACTERES for s in doc.secciones)
    assert sum(s.texto.count("x") for s in doc.secciones) == 3 * len(parrafo)


def test_a_single_huge_paragraph_is_not_cut() -> None:
    enorme = "y" * (MAX_CARACTERES + 50)
    doc = fragmentar_markdown(f"## Una\n{enorme}\n\n\n\ncorto")

    assert [s.texto for s in doc.secciones] == [enorme, "corto"]
