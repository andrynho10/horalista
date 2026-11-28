"""Provider adapters: translation to/from each SDK, tested offline with fake clients."""

from decimal import Decimal
from typing import Any

import anthropic
import httpx2
import openai
import pytest
from anthropic.types.beta import BetaMessage
from openai.types.chat import ChatCompletion
from pydantic import SecretStr

from horalista.agente.costos import costo_usd
from horalista.agente.proveedores.claude import (
    AnthropicProvider,
    a_mensajes_claude,
    desde_respuesta_claude,
)
from horalista.agente.proveedores.fabrica import crear_proveedor
from horalista.agente.proveedores.fake import FakeProvider
from horalista.agente.proveedores.openai_compatible import (
    OllamaProvider,
    OpenAIProvider,
    a_mensajes_openai,
    desde_respuesta_openai,
)
from horalista.agente.tipos import (
    DefinicionHerramienta,
    ErrorProveedor,
    LlamadaHerramienta,
    Mensaje,
    Uso,
)
from horalista.config import Settings

LLAMADA = LlamadaHerramienta(id="t1", nombre="buscar_servicios", argumentos={"consulta": "corte"})
CONVERSACION = [
    Mensaje(rol="usuario", texto="¿Qué servicios hay?"),
    Mensaje(rol="asistente", texto="Reviso.", llamadas=[LLAMADA]),
    Mensaje(rol="herramienta", llamada_id="t1", texto='{"servicios": []}'),
    Mensaje(rol="herramienta", llamada_id="t2", texto='{"error": "x"}', es_error=True),
]
HERRAMIENTAS = [DefinicionHerramienta(nombre="buscar_servicios", descripcion="d", esquema={})]


# --- Claude -------------------------------------------------------------------------------


def _mensaje_claude(**cambios: Any) -> BetaMessage:
    datos: dict[str, Any] = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [
            {"type": "text", "text": "Busco eso."},
            {"type": "tool_use", "id": "tu_1", "name": "buscar_servicios", "input": {"q": 1}},
        ],
        "stop_reason": "tool_use",
        "stop_sequence": None,
        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_read_input_tokens": 900,
            "cache_creation_input_tokens": 0,
        },
    }
    datos.update(cambios)
    return BetaMessage.model_validate(datos)


def test_claude_groups_consecutive_tool_results_in_one_user_message() -> None:
    mensajes = a_mensajes_claude(CONVERSACION, "claude-opus-5-5")

    assert [m["role"] for m in mensajes] == ["user", "assistant", "user"]
    resultados = mensajes[2]["content"]
    assert isinstance(resultados, list)
    assert [r["tool_use_id"] for r in resultados] == ["t1", "t2"]  # type: ignore[index]
    assert resultados[1]["is_error"] is True  # type: ignore[index]


def test_claude_replays_its_own_raw_blocks_unchanged() -> None:
    respuesta = desde_respuesta_claude(_mensaje_claude())

    reproducido = a_mensajes_claude([respuesta.mensaje], "claude-opus-5-5")[0]
    otro_modelo = a_mensajes_claude([respuesta.mensaje], "claude-haiku-5-5")[0]

    assert reproducido["content"] == respuesta.mensaje.crudo["contenido"]  # type: ignore[index]
    # A different model gets a rebuilt message (thinking blocks are model-bound).
    assert otro_modelo["content"][1] == {  # type: ignore[index]
        "type": "tool_use",
        "id": "tu_1",
        "name": "buscar_servicios",
        "input": {"q": 1},
    }


def test_claude_response_is_translated() -> None:
    respuesta = desde_respuesta_claude(_mensaje_claude())

    assert respuesta.mensaje.texto == "Busco eso."
    assert respuesta.mensaje.llamadas[0].nombre == "buscar_servicios"
    assert respuesta.motivo_fin == "herramientas"
    assert respuesta.uso.tokens_cache_lectura == 900
    assert respuesta.uso.tokens_entrada_total == 1000


def test_claude_refusal_is_flagged() -> None:
    respuesta = desde_respuesta_claude(
        _mensaje_claude(content=[{"type": "text", "text": ""}], stop_reason="refusal")
    )

    assert respuesta.motivo_fin == "rechazo"


class _Mensajes:
    def __init__(self, respuesta: BetaMessage | Exception) -> None:
        self.respuesta = respuesta
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> BetaMessage:
        self.kwargs = kwargs
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


class _ClienteClaude:
    def __init__(self, respuesta: BetaMessage | Exception) -> None:
        self.messages = _Mensajes(respuesta)
        self.beta = self


async def _generar(proveedor: AnthropicProvider) -> None:
    await proveedor.generar(
        sistema="fijo", contexto="hoy", mensajes=CONVERSACION[:1], herramientas=HERRAMIENTAS
    )


async def test_claude_request_caches_the_stable_prompt_and_enables_fallbacks() -> None:
    cliente = _ClienteClaude(_mensaje_claude())
    proveedor = AnthropicProvider(cliente=cliente, esfuerzo="low")  # type: ignore[arg-type]

    await _generar(proveedor)

    kwargs = cliente.messages.kwargs
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["output_config"] == {"effort": "low"}
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in kwargs["system"][1]  # the date is not cached
    assert kwargs["fallbacks"] == "default"
    assert kwargs["tools"][0]["name"] == "buscar_servicios"


async def test_claude_models_without_fallback_support_do_not_send_it() -> None:
    cliente = _ClienteClaude(_mensaje_claude())
    proveedor = AnthropicProvider(modelo="claude-haiku-5-5", cliente=cliente)  # type: ignore[arg-type]

    await _generar(proveedor)

    assert "fallbacks" not in cliente.messages.kwargs


async def test_claude_sdk_errors_become_provider_errors() -> None:
    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))
    proveedor = AnthropicProvider(cliente=_ClienteClaude(error))  # type: ignore[arg-type]

    with pytest.raises(ErrorProveedor):
        await _generar(proveedor)


# --- OpenAI-compatible --------------------------------------------------------------------


def _completion(argumentos: str, finish: str = "tool_calls") -> ChatCompletion:
    return ChatCompletion.model_validate(
        {
            "id": "c1",
            "object": "chat.completion",
            "created": 0,
            "model": "modelo-x",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {"name": "buscar_servicios", "arguments": argumentos},
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 55},
        }
    )


def test_openai_messages_use_system_and_tool_roles() -> None:
    mensajes = a_mensajes_openai("instrucciones", CONVERSACION)

    assert [m["role"] for m in mensajes] == ["system", "user", "assistant", "tool", "tool"]
    asistente: Any = mensajes[2]
    assert asistente["tool_calls"][0]["function"]["arguments"] == '{"consulta": "corte"}'


def test_openai_response_is_translated() -> None:
    respuesta = desde_respuesta_openai(_completion('{"consulta": "barba"}'))

    assert respuesta.mensaje.llamadas[0].argumentos == {"consulta": "barba"}
    assert respuesta.motivo_fin == "herramientas"
    assert respuesta.uso.tokens_entrada == 50


def test_openai_invalid_json_arguments_are_kept_for_validation() -> None:
    respuesta = desde_respuesta_openai(_completion('{"consulta": '))

    assert respuesta.mensaje.llamadas[0].argumentos == {"_json_invalido": '{"consulta": '}


def test_openai_provider_requires_an_explicit_model() -> None:
    with pytest.raises(ValueError, match="LLM_MODEL"):
        OpenAIProvider(modelo="", api_key="x")


async def test_openai_sdk_errors_become_provider_errors() -> None:
    class _Completions:
        async def create(self, **_: Any) -> ChatCompletion:
            raise openai.APIConnectionError(request=httpx2.Request("POST", "https://x"))

    class _Cliente:
        def __init__(self) -> None:
            self.chat = self
            self.completions = _Completions()

    proveedor = OpenAIProvider(modelo="m", cliente=_Cliente())  # type: ignore[arg-type]

    with pytest.raises(ErrorProveedor):
        await proveedor.generar(sistema="s", contexto="c", mensajes=[], herramientas=[])


# --- factory and costs --------------------------------------------------------------------


def test_factory_builds_the_configured_provider() -> None:
    assert isinstance(crear_proveedor(Settings(llm_provider="fake")), FakeProvider)
    claude = crear_proveedor(
        Settings(llm_provider="anthropic", anthropic_api_key=SecretStr("sk-test"))
    )
    assert (claude.nombre, claude.modelo) == ("anthropic", "claude-opus-5-5")
    ollama = crear_proveedor(Settings(llm_provider="ollama", llm_model="llama3.1"))
    assert isinstance(ollama, OllamaProvider)
    openai_ = crear_proveedor(
        Settings(llm_provider="openai", llm_model="m", openai_api_key=SecretStr("sk-test"))
    )
    assert openai_.nombre == "openai"


def test_cost_uses_cache_multipliers() -> None:
    uso = Uso(
        tokens_entrada=1_000_000,
        tokens_salida=1_000_000,
        tokens_cache_lectura=1_000_000,
        tokens_cache_escritura=1_000_000,
    )

    # Opus 5.5: 4 (input) + 20 (output) + 0.4 (cache read) + 5 (cache write) = 29.4
    assert costo_usd("claude-opus-5-5", uso) == Decimal("29.400000")


def test_unknown_model_cost_is_unknown_not_zero() -> None:
    assert costo_usd("modelo-desconocido", Uso(tokens_entrada=10)) is None


def test_empty_settings_count_as_not_set() -> None:
    """Docker Compose passes unset variables as "": they must not become a key or a URL."""
    proveedor = crear_proveedor(
        Settings(
            llm_provider="openai",
            llm_model="m",
            openai_api_key=SecretStr("sk-test"),
            openai_base_url="",
        )
    )

    assert str(proveedor._cliente.base_url).startswith("https://api.openai.com")  # type: ignore[attr-defined]
