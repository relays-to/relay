"""Sitemap configuration for all public pages."""

from django.apps import apps
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from alternative_to.content import AlternativeToContent
from captains_log.content import CaptainsLogContent
from docs.content import DocsContent
from know_how.content import KnowHowContent
from legal.content import LegalContent


class ProductSitemap(Sitemap):
    """Marketing product pages."""

    changefreq = "weekly"
    PRIORITIES = {
        "home": 1.0,
        "open-source": 0.5,
    }

    def items(self):
        return list(self.PRIORITIES)

    def location(self, item):
        return reverse(item)

    def priority(self, item):
        return self.PRIORITIES[item]


class LegalSitemap(Sitemap):
    """Imprint, terms, and privacy pages."""

    changefreq = "monthly"
    priority = 0.3

    def items(self):
        return sorted(LegalContent.slugs)

    def location(self, slug):
        return reverse(f"legal:{slug}")

    def lastmod(self, slug):
        return LegalContent.get_article_modified_at(slug)


class MarkdownSitemap(Sitemap):
    changefreq = "monthly"
    priority = 0.6

    def items(self):
        return [slug for slug, _ in self.content.get_articles()]

    def location(self, slug):
        return reverse(self.url_name, args=[slug])

    def lastmod(self, slug):
        return self.content.get_article_modified_at(slug)


class DocsSitemap(MarkdownSitemap):
    """One entry per product documentation article."""

    content = DocsContent
    url_name = "docs:detail"


class KnowHowSitemap(MarkdownSitemap):
    """One entry per know-how article."""

    content = KnowHowContent
    url_name = "know_how:detail"


class AlternativeToSitemap(MarkdownSitemap):
    """One entry per alternative-to comparison article."""

    content = AlternativeToContent
    url_name = "alternative_to:detail"


class StationLogSitemap(MarkdownSitemap):
    """One entry per station log product update."""

    content = CaptainsLogContent
    url_name = "captains_log:detail"


class DomainCheckListSitemap(Sitemap):
    """The public domain check index."""

    changefreq = "daily"
    priority = 0.7

    def items(self):
        return ["domain_check:list"]

    def location(self, item):
        return reverse(item)


class DomainCheckSitemap(Sitemap):
    """One entry per published domain check."""

    changefreq = "daily"
    priority = 0.4

    def items(self):
        # The import graph keeps well_known out of domains, so go through the
        # app registry instead of importing the model.
        domain_check = apps.get_model("domains", "DomainCheck")
        return domain_check.objects.filter(
            status=domain_check.Status.COMPLETE
        ).order_by("name")

    def location(self, check):
        return check.get_absolute_url()

    def lastmod(self, check):
        return check.modified_at
