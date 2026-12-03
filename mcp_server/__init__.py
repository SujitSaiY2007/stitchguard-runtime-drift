"""Droppable, read-only MCP server that exposes StitchGuard analysis to Kiro.

Nothing outside this package imports it or the ``mcp`` SDK, so deleting the
package leaves the rest of StitchGuard working. The package import itself stays
empty: the SDK loads only when ``mcp_server.stitchguard_mcp`` is imported.
"""
