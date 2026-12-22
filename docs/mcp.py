"""Expose the product documentation to MCP clients."""

from fastmcp.resources.types import TextResource
from fastmcp.server.providers import LocalProvider

from .content import DocsContent


def register_components(provider: LocalProvider) -> None:
    """Expose one text resource per documentation article."""
    for slug, metadata in DocsContent.get_articles():
        provider.add_resource(
            TextResource(
                uri=f"docs://{slug}",
                name=slug,
                title=metadata["name"],
                description=metadata.get("description", ""),
                mime_type="text/markdown",
                text=DocsContent.render_article(slug),
            )
        )
