"""Template tags for structured data and canonical URLs."""

import json

from django import template
from django.conf import settings
from django.templatetags.static import static
from django.utils.safestring import mark_safe

register = template.Library()


class StructuredData:
    """Create the JSON-LD graph and canonical URL for a page."""

    SITE_NAME = "relay"
    SITE_DESCRIPTION = (
        "Email sending, receiving, and reputation monitoring for developers, "
        "with near-zero configuration."
    )
    ARTICLE_TYPES = {
        "docs": "TechArticle",
        "know_how": "TechArticle",
        "alternative_to": "Article",
        "captains_log": "BlogPosting",
    }

    def __init__(self, context):
        self.context = context
        self.request = context["request"]
        self.site_url = self.request.build_absolute_uri("/")
        self.page_url = self.get_canonical_url(context)

    @classmethod
    def get_canonical_url(cls, context) -> str:
        """Return the absolute canonical URL without tracking parameters."""
        request = context["request"]
        url = request.build_absolute_uri(request.path)
        page = request.GET.get("page", "")
        if context.get("paginator") and page.isdigit() and page != "1":
            url = f"{url}?page={page}"
        return url

    def get_article(self) -> dict | None:
        """Return Article structured data for an editorial page."""
        namespace = getattr(self.request.resolver_match, "namespace", "")
        article_type = self.ARTICLE_TYPES.get(namespace)
        title = self.context.get("title")
        if not article_type or not title:
            return None
        article = {
            "@type": article_type,
            "@id": f"{self.page_url}#article",
            "headline": str(title),
            "description": str(
                self.context.get("meta_description") or self.SITE_DESCRIPTION
            ),
            "mainEntityOfPage": self.page_url,
            "isPartOf": {"@id": f"{self.site_url}#website"},
            "publisher": {"@id": f"{self.site_url}#organization"},
        }
        if modified_at := self.context.get("modified_at"):
            article["dateModified"] = modified_at.isoformat()
        if published_at := self.context.get("date"):
            article["datePublished"] = published_at.isoformat()
        if author := self.context.get("author"):
            article["author"] = {"@type": "Person", "name": str(author)}
        return article

    def get_breadcrumbs(self) -> dict | None:
        """Return BreadcrumbList structured data for the current page."""
        breadcrumbs = [
            breadcrumb
            for breadcrumb in self.context.get("breadcrumbs") or []
            if breadcrumb.get("title")
        ]
        if len(breadcrumbs) < 2:
            return None
        items = []
        for position, breadcrumb in enumerate(breadcrumbs, start=1):
            item = {
                "@type": "ListItem",
                "position": position,
                "name": str(breadcrumb["title"]),
            }
            if url := breadcrumb.get("url"):
                item["item"] = self.request.build_absolute_uri(url)
            elif position == len(breadcrumbs):
                item["item"] = self.page_url
            items.append(item)
        return {"@type": "BreadcrumbList", "itemListElement": items}

    def get_product(self) -> dict | None:
        """Return Product and Offer structured data for the pricing page."""
        if getattr(self.request.resolver_match, "url_name", None) != "home":
            return None
        price = f"{settings.PRICE_PER_1000_MESSAGES:.2f}"
        return {
            "@type": "Product",
            "name": self.SITE_NAME,
            "description": self.SITE_DESCRIPTION,
            "category": "Email infrastructure",
            "brand": {"@id": f"{self.site_url}#organization"},
            "image": self.request.build_absolute_uri(static("img/og-image.png")),
            "url": self.page_url,
            "offers": {
                "@type": "Offer",
                "url": self.page_url,
                "priceCurrency": "EUR",
                "price": price,
                "priceSpecification": {
                    "@type": "UnitPriceSpecification",
                    "price": price,
                    "priceCurrency": "EUR",
                    "unitText": "1,000 emails",
                },
                "description": (
                    f"First {settings.FREE_MONTHLY_MESSAGES:,} emails free each month."
                ),
            },
        }

    def get_graph(self) -> list[dict]:
        """Return the schema.org graph for the current page."""
        graph = [
            {
                "@type": "Organization",
                "@id": f"{self.site_url}#organization",
                "name": self.SITE_NAME,
                "url": self.site_url,
                "description": self.SITE_DESCRIPTION,
                "logo": self.request.build_absolute_uri(
                    static("img/apple-touch-icon.png")
                ),
                "sameAs": ["https://www.linkedin.com/company/relays-to/"],
            },
            {
                "@type": "WebSite",
                "@id": f"{self.site_url}#website",
                "url": self.site_url,
                "name": self.SITE_NAME,
                "inLanguage": self.context.get("LANGUAGE_CODE", "en"),
                "publisher": {"@id": f"{self.site_url}#organization"},
            },
        ]
        if product := self.get_product():
            graph.append(product)
        if article := self.get_article():
            graph.append(article)
        if breadcrumbs := self.get_breadcrumbs():
            graph.append(breadcrumbs)
        return graph

    def render(self) -> str:
        """Return the JSON-LD script element for the current page."""
        payload = (
            json.dumps({"@context": "https://schema.org", "@graph": self.get_graph()})
            .replace("&", "\\u0026")
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
        )
        return mark_safe(  # noqa: S308 - JSON is escaped for the script context
            f'<script type="application/ld+json">{payload}</script>'
        )


@register.simple_tag(takes_context=True)
def get_canonical_url(context) -> str:
    """Return the canonical URL for the current request."""
    return StructuredData.get_canonical_url(context)


@register.simple_tag(takes_context=True)
def render_structured_data(context) -> str:
    """Return the JSON-LD graph for the current page."""
    return StructuredData(context).render()
