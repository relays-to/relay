from django.conf import settings
from django.http import Http404, HttpResponse
from django.http.request import validate_host

from .views import MtaStsAuthorizeView, MtaStsPolicyView


class MtaStsHostMiddleware:
    """Serve MTA-STS policy and robots.txt, and approve on-demand TLS before ALLOWED_HOSTS."""

    ROBOTS_TXT = "User-agent: *\nDisallow: /\n"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.META.get("PATH_INFO", "")
        host = request.META.get("HTTP_HOST", "").split(":")[0].lower()
        match path, host.startswith("mta-sts."):
            # Caddy sends GET /internal/mta-sts/authorize/?domain=<requested SNI>.
            # A 200 means "issue the certificate". Any other status means "refuse".
            # The address comes from the caddy_1.on_demand_tls.permission label.
            case ("/internal/mta-sts/authorize/", _) if not validate_host(
                host, settings.ALLOWED_HOSTS
            ):
                response = MtaStsAuthorizeView.as_view()(request)
            case ("/.well-known/mta-sts.txt", True):
                try:
                    response = MtaStsPolicyView.as_view()(request)
                    if hasattr(response, "render") and callable(response.render):
                        response.render()
                except Http404:
                    response = HttpResponse(status=421)
            case ("/robots.txt", True):
                response = HttpResponse(
                    self.ROBOTS_TXT,
                    content_type="text/plain; charset=utf-8",
                )
            case _:
                response = self.get_response(request)
        return response
