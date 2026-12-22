"""Legal page index, independent of Django views."""

import pathlib

from django.conf import settings

from abstract.content import MarkdownContent


class LegalContent(MarkdownContent):
    docs_dir = pathlib.Path(settings.BASE_DIR) / "legal" / "docs"
    slugs = frozenset(path.stem for path in docs_dir.glob("*.md"))
