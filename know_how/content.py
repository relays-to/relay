"""Know-how article index, independent of Django views."""

import pathlib

from django.conf import settings
from django.template import Context, Engine

from abstract.content import MarkdownContent
from abstract.markdown import strip_frontmatter


class KnowHowContent(MarkdownContent):
    docs_dir = pathlib.Path(settings.BASE_DIR) / "know_how" / "docs"
    slugs = frozenset(path.stem for path in docs_dir.glob("*.md"))
    TEMPLATE_ENGINE = Engine(dirs=[docs_dir])
    LICENSE_MARKDOWN = (
        "This work is licensed under a "
        "[Creative Commons Attribution-ShareAlike 4.0 International License]"
        "(https://creativecommons.org/licenses/by-sa/4.0/)."
    )
    LICENSE_YAML = "CC-BY-SA-4.0"

    @classmethod
    def render_article(cls, slug: str) -> str:
        """Render the know-how article with the given slug as Markdown."""
        return (
            strip_frontmatter(
                cls.TEMPLATE_ENGINE.get_template(f"{slug}.md").render(Context({}))
            )
            + f"\n\n---\n\n{cls.LICENSE_MARKDOWN}"
        )
