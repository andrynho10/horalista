"""Build the configured provider from settings (LLM_PROVIDER, LLM_MODEL, keys)."""

from pydantic import SecretStr

from horalista.agente.proveedores.base import LLMProvider
from horalista.agente.proveedores.claude import MODELO_POR_DEFECTO, AnthropicProvider
from horalista.agente.proveedores.fake import FakeProvider
from horalista.agente.proveedores.openai_compatible import OllamaProvider, OpenAIProvider
from horalista.config import Settings


def _texto(valor: str | SecretStr | None) -> str | None:
    """Empty means "not set": Docker Compose passes unset variables as empty strings."""
    if isinstance(valor, SecretStr):
        valor = valor.get_secret_value()
    return valor or None


def crear_proveedor(settings: Settings) -> LLMProvider:
    match settings.llm_provider:
        case "anthropic":
            return AnthropicProvider(
                modelo=settings.llm_model or MODELO_POR_DEFECTO,
                esfuerzo=settings.llm_effort,
                api_key=_texto(settings.anthropic_api_key),
            )
        case "openai":
            return OpenAIProvider(
                modelo=settings.llm_model,
                api_key=_texto(settings.openai_api_key),
                base_url=_texto(settings.openai_base_url),
            )
        case "ollama":
            return OllamaProvider(modelo=settings.llm_model, base_url=settings.ollama_base_url)
        case "fake":
            return FakeProvider()  # demo mode: explains that no model is configured
