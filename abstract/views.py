import datetime as dt

from django.conf import settings
from django.db.models import Count, Max
from django.http import HttpResponse
from django.template import loader
from django.urls import resolve, reverse
from django.utils.cache import (
    patch_cache_control,
    patch_vary_headers,
)
from django.utils.formats import date_format
from django.views import generic
from django.views.decorators.http import condition

from abstract.markdown import render_markdown, strip_frontmatter

from .content import MarkdownContent


class CacheControlMixin:
    """Set cache control headers and flag `public` responses for the static chrome."""

    # Public HTML revalidates in the browser after seconds, while the shared
    # edge cache shields the origin for a minute. A deploy flushes that cache,
    # and an ETag page carries the release in its validator.
    PUBLIC_PAGE_CACHE = {
        "public": True,
        "max_age": dt.timedelta(seconds=5),
        "s_maxage": dt.timedelta(minutes=1),
        "must_revalidate": True,
    }
    cache_control: dict[str, bool | int | dt.timedelta] = {}

    def get_cache_directives(self) -> dict[str, bool | int]:
        """Return the cache control directives with durations in whole seconds."""
        return {
            directive: int(value.total_seconds())
            if isinstance(value, dt.timedelta)
            else value
            for directive, value in self.cache_control.items()
        }

    def dispatch(self, request, *args, **kwargs):
        request.public_cache = "public" in self.cache_control
        response = super().dispatch(request, *args, **kwargs)
        patch_cache_control(response, **self.get_cache_directives())
        return response


class RevalidationCacheMixin(CacheControlMixin):
    """
    Let the browser reuse a revalidating page for a moment.

    `private` keeps the shared edge cache out of it, and `max-age` lets the
    browser serve the page from its own cache before it comes back and
    revalidates against the ETag.
    """

    cache_control = {
        "private": True,
        "max_age": dt.timedelta(seconds=5),
        "must_revalidate": True,
    }


def get_release_etag(etag: str | None) -> str | None:
    """Return `etag` as a quoted ETag, scoped to the running release."""
    validator = etag.removeprefix("W/").strip('"') if etag else None
    scope = f"{settings.SENTRY_RELEASE}:" if settings.SENTRY_RELEASE else ""
    return f'"{scope}{validator}"' if validator else None


class MarkdownConditionalGetMixin:
    """Answer conditional GETs with the modification time of the Markdown source."""

    def get_modified_at(self) -> dt.datetime | None:
        """Return the modification time of the page source."""
        return None

    def get_etag(self, request) -> str | None:
        """Return the validator of the page source."""
        modified_at = self.get_modified_at()
        if modified_at is None:
            return None
        return f'"{int(modified_at.timestamp() * 1e6):x}"'

    def get_conditional_view(self, view_function):
        """Wrap `view_function` with an ETag and `Last-Modified` from the source."""
        return condition(
            etag_func=lambda request, *args, **kwargs: get_release_etag(
                self.get_etag(request)
            ),
            last_modified_func=lambda request, *args, **kwargs: self.get_modified_at(),
        )(view_function)


class ConditionalGetMixin(RevalidationCacheMixin):
    """Answer conditional GETs with an ETag and `Last-Modified` from the object."""

    def get_last_modified(self, page_object) -> dt.datetime:
        """Return the timestamp of `page_object`'s newest change."""
        return page_object.modified_at

    def get_etag(self, page_object) -> str:
        """Return the ETag for `page_object`."""
        modified_at = self.get_last_modified(page_object)
        return f'"{int(page_object.pk):x}-{int(modified_at.timestamp() * 1e6):x}"'

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        return condition(
            etag_func=lambda request, *args, **kwargs: get_release_etag(
                self.get_etag(self.object)
            ),
            last_modified_func=lambda request, *args, **kwargs: self.get_last_modified(
                self.object
            ),
        )(
            lambda request: self.render_to_response(
                self.get_context_data(object=self.object)
            )
        )(request)


class ConditionalGetListMixin(RevalidationCacheMixin):
    """Answer conditional GETs for a list with an ETag and `Last-Modified` from its newest row."""

    def get_list_summary(self, queryset) -> tuple[int, dt.datetime | None]:
        """Return the number of rows and the newest modification time of the list."""
        summary = queryset.aggregate(
            count=Count("pk"),
            modified_at=Max("modified_at"),
        )
        return summary["count"], summary["modified_at"]

    def get_list_etag(self, count: int, modified_at: dt.datetime | None) -> str:
        """Return the ETag of the list summary."""
        if modified_at is None:
            return f'"{count:x}"'
        return f'"{count:x}-{int(modified_at.timestamp() * 1e6):x}"'

    def get(self, request, *args, **kwargs):
        self.object_list = self.get_queryset()
        count, modified_at = self.get_list_summary(self.object_list)
        return condition(
            etag_func=lambda request, *args, **kwargs: get_release_etag(
                self.get_list_etag(count, modified_at)
            ),
            last_modified_func=lambda request, *args, **kwargs: modified_at,
        )(lambda request: self.render_to_response(self.get_context_data()))(request)


class NoStoreCacheMixin(CacheControlMixin):
    """Prevent caching entirely with `no-store`."""

    cache_control = {"no_store": True}


class BreadcrumbViewMixin:
    """
    Create breadcrumbs by traversing parent references.

    Each view sets:
    - `title`: the breadcrumb title for this page (class attribute).
    - `parent`: the URL name of the parent page, or "" for the root.

    Override `get_title(cls, request)` for dynamic titles that depend on
    the request (for example, the current org name from `request.current_org`).
    Override `get_url(cls, request)` for URL patterns that need kwargs
    from the request (for example, org-scoped views).
    """

    title: str = ""
    parent: str = ""

    @classmethod
    def get_title(cls, request=None) -> str:
        """Return the breadcrumb title for this page."""
        title = str(cls.title)
        return f"{title[:1].upper()}{title[1:]}" if title else ""

    @classmethod
    def get_url(cls, request) -> str | None:
        """Return the URL for this view's parent, or None if this is the root."""
        if not cls.parent:
            return None
        return reverse(cls.parent)

    def get_page_title(self) -> str:
        """Name the current view for breadcrumbs and share cards, falling back to the object string."""
        if not (title := self.get_title(self.request)):
            title = (
                str(page_object)
                if (page_object := getattr(self, "object", None))
                else ""
            )
        return title

    def get_breadcrumbs(self):
        """Create the breadcrumb chain by traversing parents to the root."""
        breadcrumbs = [{"title": self.get_page_title(), "url": None}]

        url = self.get_url(self.request)
        while url:
            match = resolve(url)
            view_class = getattr(match.func, "view_class", None)
            if view_class and hasattr(view_class, "get_title"):
                title = view_class.get_title(self.request)
                breadcrumbs.append({"title": title, "url": url})
                url = view_class.get_url(self.request)
            else:
                breadcrumbs.append({"title": "", "url": url})
                break

        breadcrumbs.reverse()
        return breadcrumbs

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | {
            "breadcrumbs": self.get_breadcrumbs(),
            "page_title": self.get_page_title(),
        }


class MarkdownView(
    MarkdownConditionalGetMixin,
    CacheControlMixin,
    BreadcrumbViewMixin,
    generic.TemplateView,
):
    """Render Markdown files in a template."""

    template_name = "abstract/markdown.html"

    title: str = ""
    """Page title."""
    markdown_template: str = ""
    """Template name of the markdown file to render."""
    toc_levels: str = "2-3"
    content: type[MarkdownContent] | None = None
    cache_control = CacheControlMixin.PUBLIC_PAGE_CACHE

    def get_markdown_template(self):
        """Return the markdown template name for this view."""
        return self.markdown_template

    def get_markdown_slug(self) -> str:
        """Return the article slug of the Markdown template."""
        return self.get_markdown_template().removesuffix(".md")

    def get_modified_at(self):
        if self.content is None:
            return None
        return self.content.get_article_modified_at(self.get_markdown_slug())

    def get_etag(self, request):
        modified_at = self.get_modified_at()
        if modified_at is None:
            return None
        representation = "markdown" if self.is_markdown_request(request) else "html"
        return f'"{representation}-{int(modified_at.timestamp() * 1e6):x}"'

    @staticmethod
    def is_markdown_request(request) -> bool:
        """Return whether the request asks for the raw Markdown source."""
        return bool(
            request.GET.get("md")
            or "text/markdown" in request.headers.get("Accept", "")
        )

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        patch_vary_headers(response, ["Accept"])
        return response

    def get(self, request, *args, **kwargs):
        return self.get_conditional_view(self.get_page)(request, *args, **kwargs)

    def get_page(self, request, *args, **kwargs):
        if self.is_markdown_request(request):
            return self.render_markdown(request, **kwargs)
        return super().get(request, *args, **kwargs)

    async def aget(self, request, *args, **kwargs):
        return await self.get_conditional_view(self.aget_page)(request, *args, **kwargs)

    async def aget_page(self, request, *args, **kwargs):
        if self.is_markdown_request(request):
            return self.render_markdown(request, **kwargs)
        return await super().aget(request, *args, **kwargs)

    def render_markdown(self, request, **kwargs):
        """
        Return the raw Markdown source as a text/markdown response.

        Frontmatter is stripped so metadata is not exposed in the raw
        Markdown endpoint of generic views.
        """
        context = self.get_context_data(**kwargs)
        markdown_text = loader.get_template(self.get_markdown_template()).render(
            context=context, request=request
        )
        return HttpResponse(
            strip_frontmatter(markdown_text),
            content_type="text/markdown; charset=utf-8",
        )

    def get_context_data(self, **kwargs):
        modified_at = self.get_modified_at()
        last_updated = date_format(modified_at, "F j, Y") if modified_at else None
        return super().get_context_data(**kwargs) | {
            "title": self.title,
            "meta_description": getattr(self, "description", ""),
            "markdown_template": self.get_markdown_template(),
            "toc_levels": self.toc_levels,
            "last_updated": last_updated,
            "modified_at": modified_at,
        }


class MarkdownListView(
    MarkdownConditionalGetMixin,
    CacheControlMixin,
    BreadcrumbViewMixin,
    generic.TemplateView,
):
    """Display all Markdown articles in a docs directory."""

    cache_control = CacheControlMixin.PUBLIC_PAGE_CACHE
    parent = "home"
    content: type[MarkdownContent]

    def get_modified_at(self):
        return self.content.get_latest_modified_at()

    def get_etag(self, request):
        modified_at = self.get_modified_at()
        if modified_at is None:
            return None
        return f'"{len(self.content.slugs):x}-{int(modified_at.timestamp() * 1e6):x}"'

    def get(self, request, *args, **kwargs):
        return self.get_conditional_view(super().get)(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | {
            "articles": [
                {
                    "slug": slug,
                    "title": metadata["name"],
                    "description": render_markdown(metadata.get("description", "")),
                    "date": metadata.get("date"),
                }
                for slug, metadata in self.content.get_articles()
            ],
        }


class MarkdownArticleDetailView(MarkdownView):
    """Render a single Markdown article from a docs directory."""

    content: type[MarkdownContent]

    @classmethod
    def get_title(cls, request):
        slug = request.resolver_match.kwargs["slug"]
        return cls.content.get_article_metadata(slug)["name"]

    def get_markdown_template(self):
        return f"{self.kwargs['slug']}.md"

    def get_context_data(self, **kwargs):
        metadata = self.content.get_article_metadata(self.kwargs["slug"])
        return super().get_context_data(**kwargs) | {
            "title": metadata["name"],
            "meta_description": metadata["description"],
            "author": metadata["author"],
        }
