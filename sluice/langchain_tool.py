"""LangChain / LangGraph integration.

    from sluice.langchain_tool import sluice_tool
    agent = create_react_agent(llm, [sluice_tool()])
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from .service import get_extractor


class ExtractArgs(BaseModel):
    text: str = Field(description="One incident: one to a few raw log lines, or a ticket sentence.")
    adapter: str | None = Field(default=None, description='Optional adapter, e.g. "audio" for audio-subsystem logs.')


def _run(text: str, adapter: str | None = None) -> dict:
    return get_extractor().extract([text], adapter)[0]


def sluice_tool():
    """A StructuredTool an LLM agent can call to parse a log incident into a record."""
    from langchain_core.tools import StructuredTool

    return StructuredTool.from_function(
        func=_run,
        name="extract_incident",
        description=("Parse a raw multimedia pipeline log incident into a structured record "
                     "(subsystem, severity, component, event type, error code, device, codec, resolution, fps, duration, count). "
                     "Values are copied verbatim from the input; a low `confidence` means the record needs checking."),
        args_schema=ExtractArgs,
    )


def openai_function_schema() -> dict:
    """The same tool as an OpenAI-style function definition, for frameworks that take raw JSON schema."""
    return {"type": "function", "function": {"name": "extract_incident", "description": sluice_tool().description,
                                             "parameters": ExtractArgs.model_json_schema()}}
