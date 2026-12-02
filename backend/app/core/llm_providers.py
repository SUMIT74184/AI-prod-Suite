"""
core/llm_providers.py
=====================
The AI providers a workspace can bring its own key for (Settings -> AI models).

Two wire protocols cover all of them:

    anthropic  Claude models through the official Anthropic SDK
    openai     the OpenAI chat-completions format, which OpenAI, Gemini (its
               OpenAI-compatible endpoint), Mistral, DeepSeek, OpenRouter, Groq,
               xAI, Together and most routers and local servers speak

"custom" is any other OpenAI-compatible endpoint (LiteLLM, OmniRoute, vLLM,
Ollama...): the user gives its base URL. Its address is checked before every
call (see core/llm_connectors.py) so it can't be used to reach the server's
own network.

`suggested` models are shown before the provider's model list has loaded;
the settings page lists the provider's real models from its /models endpoint.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    protocol: str                     # "anthropic" or "openai"
    base_url: Optional[str]           # None: the user supplies it ("custom")
    key_url: str = ""                 # where to create a key
    key_prefix: str = ""              # typical start of a key, for the placeholder only
    note: str = ""
    suggested: List[str] = field(default_factory=list)


PROVIDERS: Dict[str, Provider] = {p.id: p for p in [
    Provider("anthropic", "Anthropic (Claude)", "anthropic", "https://api.anthropic.com",
             key_url="https://console.anthropic.com/settings/keys", key_prefix="sk-ant-",
             note="Claude models with an Anthropic API key. Claude Pro/Max subscriptions can't be used here.",
             suggested=["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]),
    Provider("openai", "OpenAI", "openai", "https://api.openai.com/v1",
             key_url="https://platform.openai.com/api-keys", key_prefix="sk-",
             note="GPT and Codex models with an OpenAI API key. ChatGPT subscriptions can't be used here."),
    Provider("gemini", "Google Gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai",
             key_url="https://aistudio.google.com/apikey", key_prefix="AIza",
             note="Also used to index documents for the Research Assistant."),
    Provider("mistral", "Mistral", "openai", "https://api.mistral.ai/v1",
             key_url="https://console.mistral.ai/api-keys"),
    Provider("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1",
             key_url="https://platform.deepseek.com/api_keys", key_prefix="sk-",
             suggested=["deepseek-chat", "deepseek-reasoner"]),
    Provider("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1",
             key_url="https://openrouter.ai/keys", key_prefix="sk-or-",
             note="One key for hundreds of models from many providers, including free ones."),
    Provider("groq", "Groq", "openai", "https://api.groq.com/openai/v1",
             key_url="https://console.groq.com/keys", key_prefix="gsk_"),
    Provider("xai", "xAI (Grok)", "openai", "https://api.x.ai/v1",
             key_url="https://console.x.ai", key_prefix="xai-"),
    Provider("together", "Together AI", "openai", "https://api.together.xyz/v1",
             key_url="https://api.together.ai/settings/api-keys"),
    Provider("custom", "Custom endpoint", "openai", None,
             note="Any OpenAI-compatible API: LiteLLM, OmniRoute, vLLM, Azure-hosted proxies and other routers. "
                  "Give the base URL that ends before /chat/completions."),
]}

# Old Prompt library provider names -> provider ids
LEGACY_NAMES = {"openai": "openai", "anthropic": "anthropic", "gemini": "gemini", "google": "gemini",
                "openrouter": "openrouter"}


def get(provider_id: str) -> Optional[Provider]:
    return PROVIDERS.get(provider_id)


def public_list() -> List[dict]:
    return [{"id": p.id, "name": p.name, "protocol": p.protocol, "needs_base_url": p.base_url is None,
             "key_url": p.key_url, "key_prefix": p.key_prefix, "note": p.note, "suggested": p.suggested}
            for p in PROVIDERS.values()]
