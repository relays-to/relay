"""Expose the know-how articles to MCP clients."""

from fastmcp.resources.types import TextResource
from fastmcp.server.providers import LocalProvider

from .content import KnowHowContent


def register_components(provider: LocalProvider) -> None:
    """Expose one text resource per know-how article."""
    for slug, metadata in KnowHowContent.get_articles():
        provider.add_resource(
            TextResource(
                uri=f"know-how://{slug}",
                name=slug,
                title=metadata["name"],
                description=metadata.get("description", ""),
                mime_type="text/markdown",
                text=KnowHowContent.render_article(slug),
            )
        )
