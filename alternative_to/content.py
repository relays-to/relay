"""Alternative-to article index, independent of Django views."""

import pathlib

from django.conf import settings

from abstract.content import MarkdownContent


class AlternativeToContent(MarkdownContent):
    docs_dir = pathlib.Path(settings.BASE_DIR) / "alternative_to" / "docs"
    slugs = frozenset(path.stem for path in docs_dir.glob("*.md"))
