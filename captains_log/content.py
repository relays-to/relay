"""Station log product update index, independent of Django views."""

import pathlib

from django.conf import settings
from django.template import engines

from abstract.content import MarkdownContent
from abstract.markdown import render_markdown


class CaptainsLogContent(MarkdownContent):
    """Index the product updates in `product/updates`, newest first."""

    docs_dir = pathlib.Path(settings.BASE_DIR) / "product" / "updates"
    slugs = frozenset(path.stem for path in docs_dir.glob("*.md"))

    @classmethod
    def get_articles(cls):
        """Yield `(slug, metadata)` from the newest update to the oldest."""
        yield from sorted(
            super().get_articles(),
            key=lambda article: article[1]["date"],
            reverse=True,
        )

    @classmethod
    def render_body(cls, slug: str) -> str:
        """Return the update body as HTML, rendering its template tags first."""
        source = cls.get_article(slug).content
        body = engines["django"].from_string(source).render({})
        return render_markdown(body, line_breaks=False)
