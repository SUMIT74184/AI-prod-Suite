"""
LLM Adapter Factory
-------------------
Factory class to instantiate the appropriate BaseLLMAdapter subclass
based on provider string (OpenAI, Anthropic, Gemini, OpenRouter) or model name.
"""

import os
from typing import Optional

from app.core import llm_routing
from app.core.llm_errors import LLMNotConfigured
from app.prompt_playground.llm.base_adapter import BaseLLMAdapter
from app.prompt_playground.llm.openai_adapter import OpenAIAdapter
from app.prompt_playground.llm.anthropic_adapter import AnthropicAdapter
from app.prompt_playground.llm.gemini_adapter import GeminiAdapter
from app.prompt_playground.llm.openrouter_adapter import OpenRouterAdapter
from app.prompt_playground.llm.workspace_key_adapter import WorkspaceKeyAdapter

class LLMAdapterFactory:

    @staticmethod
    def get_adapter(provider: str, model: str = "", workspace_id: Optional[str] = None) -> BaseLLMAdapter:
        # "key:<id>": one of the workspace's own keys (Settings -> AI models)
        if provider.startswith("key:"):
            cred = llm_routing.credential(workspace_id, provider[4:]) if workspace_id else None
            if cred is None:
                raise LLMNotConfigured("That API key was removed or can't be read any more. "
                                       "Pick another model, or add the key again in Settings → AI models.")
            return WorkspaceKeyAdapter(cred)

        p = provider.lower().strip()
        m = model.lower().strip()

        if "openrouter" in p:
            return OpenRouterAdapter()
        elif "/" in m:
            # OpenRouter models are namespaced as "provider/model-name"
            # e.g. "google/gemini-2.0-flash-exp:free", "meta-llama/llama-3-8b-instruct:free"
            return OpenRouterAdapter()
        elif "openai" in p or "gpt" in m or m.startswith("o1"):
            return OpenAIAdapter()
        elif "anthropic" in p or "claude" in m:
            return AnthropicAdapter()
        elif "gemini" in p or "google" in p or "gemini" in m:
            return GeminiAdapter()
        else:
            # Default: prefer OpenRouter if key is configured, else OpenAI
            if os.environ.get("OPENROUTER_API_KEY", "").strip():
                return OpenRouterAdapter()
            return OpenAIAdapter()
