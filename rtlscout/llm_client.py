"""LLM client abstraction: provider-agnostic interface for chat completions."""

import json
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from openai import OpenAI, Timeout

# A stalled response otherwise blocks an agent run forever: the SDK is constructed
# without a timeout, and the react backend has no per-run wall clock to fall back on.
_READ_TIMEOUT = float(os.environ.get("RTLSCOUT_LLM_TIMEOUT", "300"))
_MAX_RETRIES = int(os.environ.get("RTLSCOUT_LLM_RETRIES", "3"))
# Each SDK's own Timeout: newer SDK majors use httpx2 and reject an httpx.Timeout.
_TIMEOUT_KW = dict(connect=15.0, write=60.0, pool=60.0)
_TIMEOUT = Timeout(_READ_TIMEOUT, **_TIMEOUT_KW)


@dataclass
class ToolCall:
    """A single tool/function call from the model."""
    id: str
    name: str
    arguments: str  # JSON string


@dataclass
class TokenUsage:
    """Token usage breakdown for a single API call."""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    # Information only, outside the totals above: how many of ``input_tokens`` the provider served from its prompt
    # cache (OpenAI-style ``prompt_tokens_details.cached_tokens``), and what it says it charged for the call in USD
    # (OpenRouter, with usage accounting on; None where no price came back). Both sum over calls.
    cached_prompt_tokens: int = 0
    cost_usd: Optional[float] = None

    @property
    def total_input(self) -> int:
        return self.input_tokens + self.cache_creation_input_tokens + self.cache_read_input_tokens

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        cost = None if self.cost_usd is None and other.cost_usd is None else (self.cost_usd or 0.0) + (other.cost_usd or 0.0)
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_creation_input_tokens=self.cache_creation_input_tokens + other.cache_creation_input_tokens,
            cache_read_input_tokens=self.cache_read_input_tokens + other.cache_read_input_tokens,
            cached_prompt_tokens=self.cached_prompt_tokens + other.cached_prompt_tokens,
            cost_usd=cost,
        )

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "total_input_tokens": self.total_input,
        }
        if self.cached_prompt_tokens:
            d["cached_prompt_tokens"] = self.cached_prompt_tokens
        if self.cost_usd is not None:
            d["cost_usd"] = round(self.cost_usd, 6)
        return d

    def summary(self) -> str:
        parts = [f"input={self.input_tokens}"]
        if self.cache_creation_input_tokens:
            parts.append(f"cache_write={self.cache_creation_input_tokens}")
        if self.cache_read_input_tokens:
            parts.append(f"cache_read={self.cache_read_input_tokens}")
        parts.append(f"output={self.output_tokens}")
        parts.append(f"total_in={self.total_input}")
        if self.cached_prompt_tokens:
            parts.append(f"cached={self.cached_prompt_tokens}")
        if self.cost_usd is not None:
            parts.append(f"cost=${self.cost_usd:.4f}")
        return " | ".join(parts)


def usage_from_openai(usage: Any) -> TokenUsage:
    """The ``usage`` block of an OpenAI-style response as :class:`TokenUsage`.

    ``input_tokens`` stays ``prompt_tokens``, every input token, as before, so token counts and list-price costs
    downstream do not change. Two figures are added for information: ``cached_prompt_tokens``, how many of those the
    provider served from its prompt cache (``prompt_tokens_details.cached_tokens``: OpenAI, Google, DeepSeek, Z.ai and
    others, directly or through OpenRouter), and ``cost_usd``, OpenRouter's charge for the request when usage
    accounting is requested.
    """
    if not usage:
        return TokenUsage()
    details = getattr(usage, "prompt_tokens_details", None)
    cached = (getattr(details, "cached_tokens", None) or 0) if details else 0
    cost = getattr(usage, "cost", None)
    return TokenUsage(input_tokens=usage.prompt_tokens or 0, output_tokens=usage.completion_tokens or 0,
                      cached_prompt_tokens=cached,
                      cost_usd=float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None)


@dataclass
class ChatResponse:
    """Standardized response from any LLM provider."""
    content: Optional[str]
    tool_calls: List[ToolCall] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    provider: Optional[str] = None       # who served the request (OpenRouter names the upstream provider)
    finish_reason: Optional[str] = None  # e.g. "stop", "tool_calls", "length" (hit the max_tokens cap)


class LLMClient(ABC):
    """Abstract base class for LLM providers."""

    def __init__(self, model: str):
        self.model = model

    @abstractmethod
    def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        tool_choice: str = "auto",
    ) -> ChatResponse:
        """Send a chat completion request and return a standardized response."""
        ...


class OpenAICompatibleClient(LLMClient):
    """Client for any server that speaks the OpenAI chat-completions API with tool calls.

    Used as is for a self-hosted model (``local:<model>``: vLLM, Ollama, llama.cpp, LM Studio, ... at
    ``base_url``, their ``/v1`` root) and subclassed for hosted providers that fix the URL. The server's own
    retry and timeout settings are the SDK's (``RTLSCOUT_LLM_TIMEOUT``, ``RTLSCOUT_LLM_RETRIES``); most local
    servers accept any non-empty API key.
    """

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str,
    ):
        super().__init__(model)
        if not base_url:
            raise ValueError("OpenAICompatibleClient needs the server's base URL (its /v1 root)")
        self._client = OpenAI(api_key=api_key, base_url=base_url,
                              timeout=_TIMEOUT, max_retries=_MAX_RETRIES)

    def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        tool_choice: str = "auto",
    ) -> ChatResponse:
        kwargs = dict(model=self.model, messages=messages)
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice
        response = self._client.chat.completions.create(**kwargs)
        msg = response.choices[0].message

        tool_calls = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                tool_calls.append(ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=tc.function.arguments,
                ))

        return ChatResponse(content=msg.content, tool_calls=tool_calls, usage=usage_from_openai(response.usage),
                            provider=getattr(response, "provider", None),
                            finish_reason=response.choices[0].finish_reason)


class DeepInfraClient(OpenAICompatibleClient):
    """OpenAI-compatible client for DeepInfra."""

    DEEPINFRA_BASE_URL = "https://api.deepinfra.com/v1/openai"

    def __init__(self, model: str, api_key: str, base_url: str = DEEPINFRA_BASE_URL):
        super().__init__(model, api_key, base_url)


class OpenRouterClient(LLMClient):
    """OpenAI-compatible client for OpenRouter."""

    OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = OPENROUTER_BASE_URL,
    ):
        super().__init__(model)
        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=_TIMEOUT,
            max_retries=_MAX_RETRIES,
            default_headers={
                "HTTP-Referer": "https://github.com/huawei-csl/rtlscout",
                "X-OpenRouter-Title": "core",
            },
        )

    def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        tool_choice: str = "auto",
    ) -> ChatResponse:
        kwargs = dict(model=self.model, messages=messages)
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice
        # RTLSCOUT_REASONING_EFFORT=low|medium|high|off overrides the model's default
        # reasoning effort (hybrid-reasoning models, e.g. kimi-k3). Unset = provider default.
        # Usage accounting: the response's usage block then carries how many prompt tokens the provider served from
        # its cache and OpenRouter's charge for the request (see usage_from_openai).
        extra_body: Dict[str, Any] = {"usage": {"include": True}}
        effort = os.environ.get("RTLSCOUT_REASONING_EFFORT")
        if effort:
            extra_body["reasoning"] = {"enabled": False} if effort == "off" else {"effort": effort}
        # RTLSCOUT_OPENROUTER_PROVIDERS=slug[,slug...] routes every request to these upstream providers only, in
        # this order, with no fallback to others (OpenRouter otherwise picks per request; one deployment was seen
        # mangling tool calls). Unset = OpenRouter's default routing.
        providers = [p.strip() for p in os.environ.get("RTLSCOUT_OPENROUTER_PROVIDERS", "").split(",") if p.strip()]
        if providers:
            extra_body["provider"] = {"order": providers, "allow_fallbacks": False}
        kwargs["extra_body"] = extra_body
        # RTLSCOUT_OPENROUTER_MAX_TOKENS caps one completion, reasoning included; a step that reasons past it comes
        # back with finish_reason "length" and no tool call. Unset = the provider's own cap (131k-943k tokens).
        max_tokens = os.environ.get("RTLSCOUT_OPENROUTER_MAX_TOKENS")
        self.max_tokens = int(max_tokens) if max_tokens else None     # the agent names it when a reply is cut off
        if self.max_tokens:
            kwargs["max_tokens"] = self.max_tokens
        # Retry transient failures (OpenRouter throttles routinely) — without it
        # a single 429/5xx blip aborts a whole multi-step agent run.
        import json as _json
        import openai as _openai
        last_err = None
        for _attempt in range(5):
            try:
                response = self._client.chat.completions.create(**kwargs)
                break
            except (_openai.APIConnectionError, _openai.APITimeoutError,
                    _openai.RateLimitError, _openai.InternalServerError,
                    _openai.APIResponseValidationError, _json.JSONDecodeError) as e:
                last_err = e
                time.sleep(15 * (_attempt + 1))
            except Exception as e:
                # A truncated/malformed response body surfaces as a bare JSON
                # parse error ("Expecting value: line N column 1") — transient.
                if any(s in str(e) for s in ("Expecting value", "Unterminated string",
                                             "Invalid control character",
                                             "Expecting ',' delimiter")):
                    last_err = e
                    time.sleep(5 * (_attempt + 1))
                else:
                    raise
        else:
            raise last_err
        msg = response.choices[0].message

        tool_calls = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                tool_calls.append(ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=tc.function.arguments,
                ))

        return ChatResponse(content=msg.content, tool_calls=tool_calls, usage=usage_from_openai(response.usage),
                            provider=getattr(response, "provider", None),
                            finish_reason=response.choices[0].finish_reason)


class AnthropicClient(LLMClient):
    """Anthropic Claude client with OpenAI-to-Claude message translation and prompt caching."""

    def __init__(self, model: str, api_key: str, prompt_caching: bool = True):
        super().__init__(model)
        self.prompt_caching = prompt_caching
        try:
            import anthropic
        except ImportError:
            raise ImportError(
                "anthropic package is required for AnthropicClient. "
                "Install it with: pip install anthropic"
            )
        self._client = anthropic.Anthropic(
            api_key=api_key, timeout=anthropic.Timeout(_READ_TIMEOUT, **_TIMEOUT_KW),
            max_retries=_MAX_RETRIES)

    def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        tool_choice: str = "auto",
    ) -> ChatResponse:
        system, converted_messages = self._convert_messages(messages)
        converted_tools = self._convert_tools(tools)

        if self.prompt_caching:
            self._inject_cache_breakpoints(system, converted_tools, converted_messages)

        kwargs = dict(
            model=self.model,
            # 32k: a 16k cap truncated hard steps to thinking-only responses
            # (no text, no tool call) and the agent loop spun on empty steps.
            max_tokens=32768,
            system=system,
            messages=converted_messages,
        )
        if converted_tools:
            kwargs["tools"] = converted_tools
            kwargs["tool_choice"] = (
                {"type": tool_choice} if tool_choice == "auto" else {"type": "any"}
            )
        # Retry the whole stream: the SDK only auto-retries request setup, and a
        # mid-stream death or transient 429/529 otherwise aborts a whole agent run.
        last_err = None
        for _attempt in range(5):
            try:
                with self._client.messages.stream(**kwargs) as _stream:
                    response = _stream.get_final_message()
                break
            except (anthropic.APIConnectionError, anthropic.InternalServerError,
                    anthropic.OverloadedError, anthropic.RateLimitError) as e:
                last_err = e
                time.sleep(15 * (_attempt + 1))
            except Exception as e:
                if "incomplete chunked read" in str(e) or "peer closed" in str(e):
                    last_err = e
                    time.sleep(5 * (_attempt + 1))
                else:
                    raise
        else:
            raise last_err

        return self._convert_response(response)

    @staticmethod
    def _convert_tools(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert OpenAI tool format to Anthropic tool format."""
        if not tools:
            return []
        converted = []
        for tool in tools:
            func = tool["function"]
            converted.append({
                "name": func["name"],
                "description": func.get("description", ""),
                "input_schema": func.get("parameters", {"type": "object", "properties": {}}),
            })
        return converted

    @staticmethod
    def _convert_messages(
        messages: List[Dict[str, Any]],
    ) -> tuple:
        """Convert OpenAI-format messages to Anthropic format.

        Returns (system_blocks, messages) where system is a list of content
        blocks and messages are converted to Anthropic format.
        """
        system = []
        converted = []

        for msg in messages:
            role = msg["role"]

            if role == "system":
                text = msg["content"] or ""
                system.append({"type": "text", "text": text})
                continue

            if role == "user":
                converted.append({"role": "user", "content": msg["content"]})
                continue

            if role == "assistant":
                content_blocks = []
                # Add text content if present
                if msg.get("content"):
                    content_blocks.append({"type": "text", "text": msg["content"]})
                # Convert tool_calls to tool_use blocks
                if msg.get("tool_calls"):
                    for tc in msg["tool_calls"]:
                        func = tc["function"]
                        try:
                            input_data = json.loads(func["arguments"])
                        except (json.JSONDecodeError, TypeError):
                            input_data = {}
                        content_blocks.append({
                            "type": "tool_use",
                            "id": tc["id"],
                            "name": func["name"],
                            "input": input_data,
                        })
                if content_blocks:
                    converted.append({"role": "assistant", "content": content_blocks})
                continue

            if role == "tool":
                # Tool results need to be grouped into a single user message
                # with tool_result content blocks. Check if the last converted
                # message is already a user message with tool_result blocks.
                tool_result_block = {
                    "type": "tool_result",
                    "tool_use_id": msg["tool_call_id"],
                    "content": msg["content"] or "",
                }
                if (
                    converted
                    and converted[-1]["role"] == "user"
                    and isinstance(converted[-1]["content"], list)
                    and converted[-1]["content"]
                    and converted[-1]["content"][0].get("type") == "tool_result"
                ):
                    converted[-1]["content"].append(tool_result_block)
                else:
                    converted.append({
                        "role": "user",
                        "content": [tool_result_block],
                    })
                continue

        return system, converted

    @staticmethod
    def _inject_cache_breakpoints(
        system: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        messages: List[Dict[str, Any]],
    ) -> None:
        """Add cache_control breakpoints to maximize prompt caching.

        Strategy (up to 4 breakpoints allowed):
        1. Last tool definition — tools are static across all steps
        2. Last system block — system prompt is static across all steps
        3. Last user/tool_result message — caches conversation history so far
        """
        # Breakpoint 1: last tool
        if tools:
            tools[-1]["cache_control"] = {"type": "ephemeral"}

        # Breakpoint 2: last system block
        if system:
            system[-1]["cache_control"] = {"type": "ephemeral"}

        # Breakpoint 3: last message in conversation (the most recent user turn)
        # Walk backwards to find the last user message and mark its last content block.
        for msg in reversed(messages):
            if msg["role"] == "user":
                content = msg["content"]
                if isinstance(content, list) and content:
                    content[-1]["cache_control"] = {"type": "ephemeral"}
                elif isinstance(content, str):
                    # Convert string content to block format so we can add cache_control
                    msg["content"] = [
                        {"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}
                    ]
                break

    @staticmethod
    def _convert_response(response) -> ChatResponse:
        """Convert Anthropic response to standardized ChatResponse."""
        content_text = None
        tool_calls = []

        for block in response.content:
            if block.type == "text":
                content_text = block.text
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    arguments=json.dumps(block.input),
                ))

        usage = TokenUsage(
            input_tokens=response.usage.input_tokens or 0,
            output_tokens=response.usage.output_tokens or 0,
            cache_creation_input_tokens=getattr(response.usage, "cache_creation_input_tokens", 0) or 0,
            cache_read_input_tokens=getattr(response.usage, "cache_read_input_tokens", 0) or 0,
        )

        return ChatResponse(content=content_text, tool_calls=tool_calls, usage=usage)
