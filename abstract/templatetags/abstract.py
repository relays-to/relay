import datetime as dt
import decimal
from html import escape
from urllib.parse import urlencode

from django.contrib.admin.templatetags.admin_urls import admin_urlname
from django.contrib.humanize.templatetags import humanize
from django.template import defaultfilters, loader
from django.template.defaulttags import register
from django.templatetags.static import static
from django.urls import NoReverseMatch, reverse
from django.utils import formats, timezone
from django.utils.safestring import mark_safe
from django.utils.translation import gettext
from humanize import naturaldelta
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

from .. import markdown
from ..open_graph import signer

register.filter(is_safe=True)(humanize.ordinal)
register.filter(is_safe=True)(humanize.intcomma)
register.filter(is_safe=True)(humanize.intword)
register.filter(is_safe=True)(humanize.apnumber)


@register.filter(expects_localtime=True)
def naturalday(value):
    """
    Format a date as a human-readable day (for example, "today", "yesterday", "Sep 13").

    Uses `SHORT_DATE_FORMAT` for dates in the current year and
    `DATE_FORMAT` for dates in other years.
    """
    if value and value.year != timezone.now().year:
        return f"{humanize.naturalday(value, 'DATE_FORMAT')}"
    return humanize.naturalday(value, "SHORT_DATE_FORMAT")


@register.filter(expects_localtime=True)
def naturaltime(value: dt.datetime):
    """
    Format a datetime as a human-readable relative time.

    Uses Django's `naturaltime` for recent values (within ±2 hours), then
    changes to longer date and time formats for older values.

    Args:
        value: The datetime to format.

    Returns:
        A human-readable time string, or the input unchanged if it is not
        a datetime.

    """
    if not isinstance(value, dt.datetime):
        return value
    now = timezone.now()
    delta = value - now
    if 2 > delta.total_seconds() / 60 / 60 > -2:
        return humanize.naturaltime(value)
    if 2 > delta.days > -2:
        return f"{humanize.naturalday(value, 'SHORT_DATE_FORMAT')} {formats.time_format(value)}"
    if value.year != now.year:
        return (
            f"{formats.date_format(value, 'DATE_FORMAT')} {formats.time_format(value)}"
        )
    return formats.date_format(value, "SHORT_DATETIME_FORMAT")


@register.simple_tag(takes_context=True)
def admin_url(context):
    """Return the admin page for the current object or object list."""
    request = context.request
    if not request.session.accessed or not request.user.is_staff:
        return ""
    if page_object := context.get("object"):
        model, url_suffix, args = type(page_object), "change", [page_object.pk]
    elif (object_list := context.get("object_list")) is not None:
        try:
            model, url_suffix, args = object_list.model, "changelist", []
        except AttributeError:
            # Merged lists paginate plain Python lists, which name no model.
            return reverse("admin:index")
    else:
        return reverse("admin:index")
    try:
        return reverse(admin_urlname(model._meta, url_suffix), args=args)
    except NoReverseMatch:
        return reverse("admin:index")


@register.inclusion_tag("abstract/social_image.html", takes_context=True)
def social_image(context, title=""):
    """Render share-card metadata for the title, falling back to the static brand card."""
    if title:
        signature = signer.sign(str(title))
        path = f"{reverse('og-image')}?{urlencode({'signature': signature})}"
        alt_text = gettext("Relay share card: %(title)s") % {"title": title}
    else:
        path = static("img/og-image.png")
        alt_text = gettext("relay logo and the tagline communication as a service")
    return {
        "image_url": context.request.build_absolute_uri(path),
        "image_alt": alt_text,
    }


@register.inclusion_tag("abstract/timestamp.html")
def timestamp(value):
    """Render a `<time>` element with naturaltime and ISO 8601 tooltip."""
    if value is None:
        return {"value": None, "iso": "", "natural": ""}
    if isinstance(value, dt.datetime) and timezone.is_aware(value):
        value = timezone.localtime(value)
    return {
        "value": value,
        "iso": value.isoformat(),
        "natural": naturaltime(value),
    }


@register.inclusion_tag("abstract/pagination.html", takes_context=True)
def pagination(context, page_obj=None):
    """
    Render a pagination nav for a Django Page object.

    Falls back to `context['page_obj']` when `page_obj` is omitted,
    so most templates can call `{% pagination %}` without an argument.
    """
    return {"page_obj": page_obj or context.get("page_obj")}


@register.inclusion_tag("abstract/tabler.html")
def tabler(name, size="4", **attributes):
    """Render a Tabler icon from the vendored sprite."""
    return {
        "name": name,
        "classes": " ".join(
            filter(
                None,
                (
                    "tabler",
                    f"size-{size}" if size else None,
                    attributes.pop("class", None),
                ),
            )
        ),
        "attrs": {
            key.replace("_", "-"): value
            for key, value in attributes.items()
            if value is not None and value is not False
        },
    }


CODE_FORMATTER = HtmlFormatter(cssclass="codehilite")


@register.filter
def highlight_code(value: str, language: str = "text") -> str:
    """
    Highlight a static code snippet with Pygments.

    When the requested language is unknown, falls back to the plain-text lexer
    and still returns a Pygments highlighted `<pre>` block.
    """
    try:
        lexer = get_lexer_by_name(language)
    except ClassNotFound:
        lexer = get_lexer_by_name("text")
    # Pygments escapes the source it highlights.
    return mark_safe(highlight(value, lexer, CODE_FORMATTER))  # noqa: S308


@register.simple_tag(takes_context=True)
def include_markdown(context, template_name, **kwargs):
    """Render a Markdown template to HTML, stripping any YAML frontmatter."""
    rendered = loader.get_template(template_name).render(
        context=context.flatten() | kwargs
    )
    return markdown.render_markdown(markdown.strip_frontmatter(rendered))


@register.filter(name="markdown")
def render_markdown(value: str) -> str:
    """Render a short Markdown string as HTML, escaping raw HTML."""
    return markdown.render_markdown(escape(value, quote=False), line_breaks=False)


@register.simple_tag(takes_context=True)
def include_markdown_table_of_contents(context, template_name, depth=None, **kwargs):
    """Render a table of contents for a Markdown template, stripping frontmatter."""
    rendered = loader.get_template(template_name).render(
        context=context.flatten() | kwargs
    )
    return markdown.render_table_of_contents(
        markdown.strip_frontmatter(rendered), depth=depth
    )


@register.filter(is_safe=True)
def percent(text, precision=-1):
    """Like floatformat, but shifted by two decimals and with a percent sign."""
    if text is None:
        return None
    text = decimal.Decimal(str(text)) * decimal.Decimal("100.00")
    # A decimal renders as digits and separators only.
    return mark_safe(  # noqa: S308
        f"{defaultfilters.floatformat(text, arg=precision)}&nbsp;&percnt;",
    )


@register.filter
def human_duration(value: dt.timedelta) -> str:
    """Render a duration in words, so a card reads at a glance."""
    return naturaldelta(value, minimum_unit="milliseconds")


@register.filter
def relative_record_name(record_name: str, domain) -> str:
    """Return the name as a DNS provider expects it, `@` at the apex."""
    match record_name:
        case name if name == domain.name:
            relative_name = "@"
        case name if name.endswith(f".{domain.name}"):
            relative_name = name.removesuffix(f".{domain.name}")
        case name:
            relative_name = name
    return relative_name
