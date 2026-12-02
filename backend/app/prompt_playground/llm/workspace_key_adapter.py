"""
Workspace Key Adapter
---------------------
Runs a Prompt library test on one of the workspace's own API keys
(Settings -> AI models). The run's provider is "key:<key id>" and its model is
the provider's model id, as listed by GET /api/py/ai/keys/{id}/models.

The call goes through core/llm_connectors.py, the same code the modules use,
so Claude goes through the Anthropic SDK and every other provider through the
OpenAI-compatible format. There is no fallback to the server's key here: a test
run is meant to measure the model that was picked.
"""

import asyncio
import threading
import time
import uuid
from typing import Any, AsyncGenerator, Dict

from app.core import llm_connectors
from app.prompt_playground.llm.base_adapter import BaseLLMAdapter
from app.prompt_playground.schemas.execution_schema import ExecuteResponse, ExecutionMetrics, ModelConfig
from app.prompt_playground.utils.pricing import calculate_cost

_DONE = object()


class WorkspaceKeyAdapter(BaseLLMAdapter):

    def __init__(self, cred: llm_connectors.Credential):
        self.cred = cred

    def _metrics(self, config: ModelConfig, elapsed: float, in_tokens: int, out_tokens: int) -> ExecutionMetrics:
        return ExecutionMetrics(
            latency_ms=round(elapsed * 1000, 2), input_tokens=in_tokens, output_tokens=out_tokens,
            total_tokens=in_tokens + out_tokens, estimated_cost_usd=calculate_cost(config.model, in_tokens, out_tokens),
            provider=self.cred.name, model=config.model,
        )

    async def generate(self, system_prompt: str, user_prompt: str, config: ModelConfig) -> ExecuteResponse:
        started = time.time()
        usage: Dict[str, Any] = {}
        try:
            text = await asyncio.to_thread(
                lambda: "".join(llm_connectors.stream(self.cred, config.model, user_prompt, system=system_prompt,
                                                      timeout=120, usage=usage)))
        except Exception as exc:
            return ExecuteResponse(
                run_id=str(uuid.uuid4()), output_text=f"Error: {exc}", rendered_system_prompt=system_prompt,
                rendered_user_prompt=user_prompt, metrics=self._metrics(config, time.time() - started, 0, 0),
                status="Error", error_message=str(exc)[:500],
            )
        in_tokens = usage.get("input_tokens") or self._estimate_tokens(system_prompt + user_prompt)
        out_tokens = usage.get("output_tokens") or self._estimate_tokens(text)
        return ExecuteResponse(
            run_id=str(uuid.uuid4()), output_text=text, rendered_system_prompt=system_prompt,
            rendered_user_prompt=user_prompt, metrics=self._metrics(config, time.time() - started, in_tokens, out_tokens),
            status="Success",
        )

    async def stream(self, system_prompt: str, user_prompt: str, config: ModelConfig) -> AsyncGenerator[str, None]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        cancel = threading.Event()

        def work() -> None:
            try:
                for chunk in llm_connectors.stream(self.cred, config.model, user_prompt, system=system_prompt,
                                                   timeout=120, cancel=cancel):
                    loop.call_soon_threadsafe(queue.put_nowait, chunk)
                loop.call_soon_threadsafe(queue.put_nowait, _DONE)
            except Exception as exc:          # includes LLMCancelled when the client leaves
                loop.call_soon_threadsafe(queue.put_nowait, exc)

        loop.run_in_executor(None, work)
        try:
            while True:
                item = await queue.get()
                if item is _DONE:
                    return
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            cancel.set()                      # stop the provider call if the reader went away
