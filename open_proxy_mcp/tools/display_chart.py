"""Mount a prepared app after the source tool has confirmed there is a view."""
from mcp.types import CallToolResult, ToolAnnotations

from open_proxy_mcp.services.widget_views import open_view


def register_tools(mcp):
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @mcp.tool(annotations=read_only)
    async def display_chart(view_id: str) -> CallToolResult:
        """Display a prepared interactive chart, meeting agenda, charter comparison or voting report.
        Use the view_id from a source tool's display instruction in the same reply.
        """
        return open_view("display_chart", view_id)

    @mcp.tool(annotations=read_only)
    async def display_value_up(view_id: str) -> CallToolResult:
        """Display a prepared value-up tracker using the view_id returned by value_up in this reply."""
        return open_view("display_value_up", view_id)
