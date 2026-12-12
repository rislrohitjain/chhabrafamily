"""Model Context Protocol (MCP 2.x) Server for Chhabra Family Tree N-Level Agentic Queries."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

import services

mcp = MCPServer("chhabrafamily-lineage")


@mcp.tool()
def resolve_person(query: str, last_member_code: str = "", language: str = "hi") -> dict[str, Any]:
    """Resolve a Chhabra family member or spouse by Hindi/English name, code, or session context."""
    return services.mcp_resolve_person(
        query=query,
        last_member_code=last_member_code or None,
        language=language,
    )


@mcp.tool()
def traverse_kinship(member_codes: list[str], relation_step: str, language: str = "hi") -> dict[str, Any]:
    """Traverse one kinship hop (son, daughter, kids, brother, sister, dada, nana, mama, chacha, bua, pote, etc.)."""
    return services.mcp_traverse_kinship(
        member_codes=member_codes,
        relation_step=relation_step,
        language=language,
    )


@mcp.tool()
def extract_member_attributes(member_codes: list[str], fields: list[str], language: str = "hi") -> dict[str, Any]:
    """Extract specific attributes (spouse, mobile, dob, city, occupation, generation, father, mother, inlaws)."""
    return services.mcp_extract_attributes(
        member_codes=member_codes,
        fields=fields,
        language=language,
    )


@mcp.tool()
def compute_relation(from_code: str, to_code: str, language: str = "hi") -> dict[str, Any]:
    """Compute exact Indian kinship label and Hindi path between two family members."""
    return services.mcp_compute_relation(from_code=from_code, to_code=to_code, language=language)


@mcp.tool()
def run_n_level_agentic_query(question: str, language: str = "hi", last_member_code: str = "") -> dict[str, Any]:
    """Execute a multi-level Hindi/Hinglish/English question using N-level MCP tool chaining."""
    return services.dispatch_mcp_tool(
        "run_n_level_agentic_query",
        {"question": question, "language": language, "last_member_code": last_member_code or None},
    )


if __name__ == "__main__":
    mcp.run()
