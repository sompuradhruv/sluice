"""Model Context Protocol server: exposes Sluice to any MCP client (desktop assistants, IDE agents, ...).

    python -m sluice.mcp_server          # stdio transport

Client configuration:

    {"mcpServers": {"sluice": {"command": "python", "args": ["-m", "sluice.mcp_server"]}}}
"""
from __future__ import annotations

try:  # mcp 2.x renamed FastMCP to MCPServer; the decorator API is the same
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from .api import read_only_query
from .schema import FIELD_DOC, SCHEMAS
from .service import get_extractor

mcp = _Server("sluice")


@mcp.tool()
def extract_incident(text: str, adapter: str | None = None) -> dict:
    """Turn one raw multimedia log incident (logcat lines, kernel lines or a ticket sentence)
    into a structured record: subsystem, severity, component, event type and any error code,
    device, codec, resolution, frame rate, duration or count that the text states.

    Copied values are guaranteed to occur in the input. `confidence` below ~0.5 means the
    text is unlike the training data and the record should be double-checked.
    Pass adapter="audio" for audio-subsystem logs.
    """
    return get_extractor().extract([text], adapter)[0]


@mcp.tool()
def extract_incidents(texts: list[str], adapter: str | None = None) -> list[dict]:
    """Batch version of extract_incident: one record per input text, same order."""
    return get_extractor().extract(texts, adapter)


@mcp.tool()
def mine_log(text: str, adapter: str | None = None) -> dict:
    """Mine a whole log excerpt. Every line at warning level or worse gets a record, a relevance
    score and an `incident` verdict; lines from components outside the model's subsystems come back
    with incident=false. Use this instead of reading a long log yourself."""
    return get_extractor().mine(text, adapter)


@mcp.tool()
def get_schema(adapter: str | None = None) -> dict:
    """The record schema: field meanings and the allowed values of the enum fields."""
    return {"fields": FIELD_DOC, **SCHEMAS["audio" if adapter == "audio" else "base"].to_json()}


@mcp.tool()
def query_eval_db(sql: str) -> dict:
    """Run one read-only SELECT against the evaluation database.
    Tables: samples, runs, predictions, train_log. Views: run_split_metrics, field_f1, micro_f1."""
    return read_only_query(sql)


if __name__ == "__main__":
    mcp.run()
