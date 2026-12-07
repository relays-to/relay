from allauth.idp.oidc.views import configuration
from django.urls import include, path

from . import views
from .sitemaps import (
    AlternativeToSitemap,
    DocsSitemap,
    DomainCheckListSitemap,
    DomainCheckSitemap,
    HomeSitemap,
    KnowHowSitemap,
    LegalSitemap,
)

app_name = "well_known"

sitemaps = {
    "home": HomeSitemap,
    "legal": LegalSitemap,
    "docs": DocsSitemap,
    "know-how": KnowHowSitemap,
    "alternative-to": AlternativeToSitemap,
    "domain-check": DomainCheckListSitemap,
    "domain-check-results": DomainCheckSitemap,
}

urlpatterns = [
    path("robots.txt", views.RobotsTxtView.as_view(), name="robots-txt"),
    path("llms.txt", views.LlmsTxtView.as_view(), name="llms-txt"),
    path("llms-full.txt", views.LlmsFullTxtView.as_view(), name="llms-full-txt"),
    path(
        "<str:key>.txt",
        views.IndexNowKeyView.as_view(),
        name="indexnow-key",
    ),
    path(
        "sitemap.xml",
        views.SitemapIndexView.as_view(),
        {"sitemaps": sitemaps},
        name="sitemap",
    ),
    path(
        "sitemap-<section>.xml",
        views.SitemapSectionView.as_view(),
        {"sitemaps": sitemaps},
        name="sitemap-section",
    ),
    # https://datatracker.ietf.org/doc/html/rfc8615
    path(
        ".well-known/",
        include(
            [
                # https://datatracker.ietf.org/doc/html/rfc9116
                path(
                    "security.txt",
                    views.SecurityTxtView.as_view(),
                    name="security-txt",
                ),
                # allauth serves the same document as .well-known/openid-configuration.
                # https://datatracker.ietf.org/doc/html/rfc8414
                path(
                    "oauth-authorization-server",
                    configuration,
                    name="oauth-authorization-server",
                ),
                # https://datatracker.ietf.org/doc/html/rfc9728
                path(
                    "oauth-protected-resource",
                    views.OAuthProtectedResourceView.as_view(),
                    name="oauth-protected-resource",
                ),
                path(
                    "oauth-protected-resource/mcp",
                    views.OAuthProtectedResourceView.as_view(),
                    name="oauth-protected-resource-mcp",
                ),
                path(
                    "mcp.json",
                    views.McpDiscoveryView.as_view(),
                    name="mcp-discovery",
                ),
            ]
        ),
    ),
]
