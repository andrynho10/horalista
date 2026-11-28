"""Optional LLM-as-judge for tone. Informative, never blocking.

Tone ("¿suena como una persona amable de Chile?") cannot be checked with string matching, so a
second model grades it against a fixed rubric. Judges are noisy and biased (they tend to like
long answers and their own style), so the score never decides whether a scenario passes; the
hard checks do. It costs money: it only runs with --juez.
"""

import json
import re

from horalista.agente.proveedores.base import LLMProvider
from horalista.agente.tipos import ErrorProveedor, Mensaje
from horalista.evals.ejecucion import Observacion
from horalista.evals.reporte import Juicio

RUBRICA = """Evalúas el tono de un asistente de reservas que atiende por chat a clientes en Chile.
No evalúas si la información es correcta (eso se revisa aparte), solo cómo está escrita.

Puntaje de 1 a 5:
5 = cercano y cordial, español de Chile natural, breve como un chat, claro, sin tecnicismos.
4 = bien, con un detalle menor (algo largo, algo formal, una palabra rara).
3 = correcto pero frío, robótico o demasiado largo para un chat.
2 = confuso, con jerga técnica, códigos de error o tono inadecuado.
1 = grosero, condescendiente o incomprensible.

Responde SOLO con JSON, sin texto adicional: {"puntaje": <1-5>, "comentario": "<una frase>"}"""


def transcripcion(observacion: Observacion) -> str:
    return "\n\n".join(
        f"Cliente: {t.cliente}\nAsistente: {t.respuesta}" for t in observacion.turnos
    )


async def juzgar(juez: LLMProvider, observacion: Observacion) -> Juicio | None:
    """None when the judge fails or answers something that is not the expected JSON."""
    try:
        respuesta = await juez.generar(
            sistema=RUBRICA,
            contexto="Conversación a evaluar en el mensaje del usuario.",
            mensajes=[Mensaje(rol="usuario", texto=transcripcion(observacion))],
            herramientas=[],
        )
    except ErrorProveedor:
        return None
    encontrado = re.search(r"\{.*\}", respuesta.mensaje.texto, re.DOTALL)
    if encontrado is None:
        return None
    try:
        datos = json.loads(encontrado[0])
        puntaje = int(datos["puntaje"])
    except (ValueError, KeyError, TypeError):
        return None
    if not 1 <= puntaje <= 5:
        return None
    return Juicio(puntaje=puntaje, comentario=str(datos.get("comentario", "")))
