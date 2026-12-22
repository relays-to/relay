"""Product documentation article index, independent of Django views."""

import pathlib

from django.conf import settings
from django.template import Context, Engine

from abstract.content import MarkdownContent
from abstract.markdown import strip_frontmatter


class DocsContent(MarkdownContent):
    docs_dir = pathlib.Path(settings.BASE_DIR) / "docs" / "docs"
    slugs = frozenset(path.stem for path in docs_dir.glob("*.md"))
    TEMPLATE_ENGINE = Engine(dirs=[docs_dir])

    @classmethod
    def render_article(cls, slug: str) -> str:
        """Render the documentation article with the given slug as Markdown."""
        return strip_frontmatter(
            cls.TEMPLATE_ENGINE.get_template(f"{slug}.md").render(Context({}))
        )
