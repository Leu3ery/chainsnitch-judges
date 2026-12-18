"""Hybrid Grok provider: xai-sdk (Responses API + native tools) and OpenAI-compatible fallback."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from openai import AsyncOpenAI
from xai_sdk import AsyncClient as XaiAsyncClient
from xai_sdk.chat import system as xai_system
from xai_sdk.chat import tool as xai_tool
from xai_sdk.chat import tool_result as xai_tool_result
from xai_sdk.chat import user as xai_user
from xai_sdk.tools import (
    code_execution,
    get_tool_call_type,
    web_search,
    x_search,
)

from backend.config import Settings
from backend.harness.tools import CLIENT_TOOL_DEFINITIONS


@dataclass
class ToolInvocation:
    call_id: str
    name: str
    args: dict[str, Any] | str
    origin: str = "client"  # "client" | "server"
    raw_type: str = "client_side_tool"


@dataclass
class PageCitation:
    url: str
    source_kind: str  # "web_search" | "x_search" | "citation"
    title: str = ""


@dataclass
class ModelTurn:
    text: str
    client_tool_calls: list[ToolInvocation] = field(default_factory=list)
    server_tool_calls: list[ToolInvocation] = field(default_factory=list)
    citations: list[PageCitation] = field(default_factory=list)
    tokens: int = 0
    cost_usd: float | None = None


class ModelSession(Protocol):
    model: str

    def add_user(self, content: str) -> None: ...
    def add_tool_result(self, call_id: str, content: str) -> None: ...
    async def next_turn(self, *, allow_tools: bool = True) -> ModelTurn: ...
    async def aclose(self) -> None: ...


class XaiSdkSession:
    """Official xAI SDK session combining native web_search, x_search, code_execution & client tools."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        system_prompt: str,
        enable_native_tools: bool = True,
        client_tools: list[dict[str, Any]] | None = None,
    ):
        self.model = model
        self._client = XaiAsyncClient(api_key=api_key)
        self._enable_native = enable_native_tools
        self._client_tool_defs = client_tools if client_tools is not None else CLIENT_TOOL_DEFINITIONS
        self._sdk_tools = self._build_sdk_tools(enable_native_tools, self._client_tool_defs)
        self._chat = self._client.chat.create(
            model=model,
            tools=self._sdk_tools,
            include=[
                "web_search_call_output",
                "x_search_call_output",
                "code_execution_call_output",
                "inline_citations",
            ],
            store_messages=True,
        )
        self._chat.append(xai_system(system_prompt))
        self._last_response_id: str | None = None

    @staticmethod
    def _build_sdk_tools(
        enable_native: bool, client_defs: list[dict[str, Any]]
    ) -> list[Any]:
        tools: list[Any] = []
        if enable_native:
            tools.extend([web_search(), x_search(), code_execution()])
        for spec in client_defs:
            if enable_native and spec["name"] == "web_search":
                continue
            tools.append(
                xai_tool(
                    name=spec["name"],
                    description=spec["description"],
                    parameters=spec["parameters"],
                )
            )
        return tools

    def add_user(self, content: str) -> None:
        self._chat.append(xai_user(content))

    def add_tool_result(self, call_id: str, content: str) -> None:
        self._chat.append(xai_tool_result(content, tool_call_id=call_id))

    async def next_turn(self, *, allow_tools: bool = True) -> ModelTurn:
        if allow_tools:
            response = await self._chat.sample()
            self._chat.append(response)
        else:
            # Final summary turn with tools disabled
            if self._last_response_id:
                final_chat = self._client.chat.create(
                    model=self.model,
                    previous_response_id=self._last_response_id,
                    tools=[],
                )
                final_chat.append(
                    xai_user(
                        "Stop investigating now. Write the final Markdown report "
                        "(Facts, Hypotheses, Open questions) citing only existing [EV-xx] IDs."
                    )
                )
                response = await final_chat.sample()
            else:
                self._chat.append(
                    xai_user(
                        "Stop investigating now. Write the final Markdown report "
                        "(Facts, Hypotheses, Open questions) with NO tool calls."
                    )
                )
                response = await self._chat.sample()

        self._last_response_id = response.id or self._last_response_id

        client_calls: list[ToolInvocation] = []
        server_calls: list[ToolInvocation] = []
        for tc in response.tool_calls:
            tc_type = get_tool_call_type(tc)
            call_id = tc.id or f"tc_{uuid.uuid4().hex[:8]}"
            fn_name = tc.function.name if tc.HasField("function") else tc_type
            raw_args = tc.function.arguments if tc.HasField("function") else "{}"
            try:
                parsed_args: dict[str, Any] | str = json.loads(raw_args) if raw_args else {}
            except ValueError:
                parsed_args = raw_args
            if tc_type == "client_side_tool":
                client_calls.append(
                    ToolInvocation(
                        call_id=call_id,
                        name=fn_name,
                        args=parsed_args,
                        origin="client",
                        raw_type=tc_type,
                    )
                )
            else:
                normalized_name = tc_type.removesuffix("_tool")
                server_calls.append(
                    ToolInvocation(
                        call_id=call_id,
                        name=fn_name or normalized_name,
                        args=parsed_args if isinstance(parsed_args, dict) else {"raw": str(parsed_args)},
                        origin="server",
                        raw_type=tc_type,
                    )
                )

        citations: list[PageCitation] = []
        seen_urls: set[str] = set()
        for inline in response.inline_citations:
            if inline.HasField("x_citation") and inline.x_citation.url:
                url = inline.x_citation.url
                if url not in seen_urls:
                    seen_urls.add(url)
                    citations.append(PageCitation(url=url, source_kind="x_search", title=f"X post: {url}"))
            elif inline.HasField("web_citation") and inline.web_citation.url:
                url = inline.web_citation.url
                if url not in seen_urls:
                    seen_urls.add(url)
                    citations.append(PageCitation(url=url, source_kind="web_search", title=f"Web source: {url}"))

        for url in response.citations:
            if url and url not in seen_urls:
                seen_urls.add(url)
                kind = "x_search" if ("x.com/" in url or "twitter.com/" in url) else "web_search"
                citations.append(PageCitation(url=url, source_kind=kind, title=f"{'X post' if kind == 'x_search' else 'Web source'}: {url}"))

        tokens = int(getattr(response.usage, "total_tokens", 0) or 0)
        return ModelTurn(
            text=(response.content or "").strip(),
            client_tool_calls=client_calls,
            server_tool_calls=server_calls,
            citations=citations,
            tokens=tokens,
            cost_usd=response.cost_usd,
        )

    async def aclose(self) -> None:
        await self._client.close()


class OpenAICompatibleSession:
    """OpenAI-compatible fallback session pointed at XAI_BASE_URL."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        system_prompt: str,
        client_tools: list[dict[str, Any]] | None = None,
    ):
        self.model = model
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        tool_defs = client_tools if client_tools is not None else CLIENT_TOOL_DEFINITIONS
        self._openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["parameters"],
                },
            }
            for t in tool_defs
        ]

    def add_user(self, content: str) -> None:
        self._messages.append({"role": "user", "content": content})

    def add_tool_result(self, call_id: str, content: str) -> None:
        self._messages.append({"role": "tool", "tool_call_id": call_id, "content": content})

    async def next_turn(self, *, allow_tools: bool = True) -> ModelTurn:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages,
        }
        if allow_tools:
            kwargs["tools"] = self._openai_tools
            kwargs["tool_choice"] = "auto"

        resp = await self._client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        assistant_entry: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        client_calls: list[ToolInvocation] = []
        if msg.tool_calls:
            assistant_entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
            for tc in msg.tool_calls:
                client_calls.append(
                    ToolInvocation(
                        call_id=tc.id,
                        name=tc.function.name,
                        args=tc.function.arguments,
                        origin="client",
                    )
                )
        self._messages.append(assistant_entry)
        tokens = int(getattr(resp.usage, "total_tokens", 0) or 0)
        cost_usd: float | None = None
        if resp.usage is not None:
            raw_cost = getattr(resp.usage, "cost", None)
            if raw_cost is None and getattr(resp.usage, "model_extra", None):
                raw_cost = resp.usage.model_extra.get("cost")
            if isinstance(raw_cost, (int, float)):
                cost_usd = float(raw_cost)
        return ModelTurn(
            text=(msg.content or "").strip(),
            client_tool_calls=client_calls,
            tokens=tokens,
            cost_usd=cost_usd,
        )

    async def aclose(self) -> None:
        await self._client.close()


def create_model_session(settings: Settings, system_prompt: str) -> ModelSession:
    if not settings.grok_configured:
        raise RuntimeError(
            "XAI_API_KEY is not configured. Add XAI_API_KEY to .env to run live Grok investigations, "
            "or play a recorded run via GET /api/replays."
        )
    if settings.grok_use_native_tools:
        return XaiSdkSession(
            api_key=settings.xai_api_key,
            model=settings.grok_model,
            system_prompt=system_prompt,
            enable_native_tools=True,
        )
    return OpenAICompatibleSession(
        api_key=settings.xai_api_key,
        base_url=settings.xai_base_url,
        model=settings.grok_model,
        system_prompt=system_prompt,
    )
