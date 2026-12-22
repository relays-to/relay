import datetime as dt

import pytest
from django.apps import apps
from django.http import Http404
from django.urls import reverse

from well_known import views


class TestSecurityTxtView:
    def test_get__serves_rfc9116_fields(self, client):
        response = client.get(reverse("well_known:security-txt"))
        assert response.status_code == 200
        assert "text/plain" in response["Content-Type"]
        body = response.content.decode()
        assert body.startswith("Contact: mailto:support@relays.to")
        assert "Contact: mailto:postmaster@relays.to" in body
        assert "Encryption: https://relays.to/security/postmaster.asc" in body
        assert "Policy: https://github.com/relays-to/relay/security" in body
        assert (
            "Acknowledgments: https://github.com/relays-to/relay/security/advisories"
            in body
        )
        assert "Preferred-Languages: en, de" in body

    def test_get__expires_within_one_year(self, client):
        response = client.get(reverse("well_known:security-txt"))
        expired_at = dt.datetime.fromisoformat(
            next(
                line.split(": ", 1)[1]
                for line in response.content.decode().splitlines()
                if line.startswith("Expires: ")
            )
        )
        checked_at = dt.datetime.now(dt.UTC)
        assert checked_at < expired_at < checked_at + dt.timedelta(days=366)

    def test_get__lists_canonical_url(self, client, settings):
        settings.PLATFORM_URL = "https://relays.to"

        response = client.get(reverse("well_known:security-txt"))

        assert (
            "Canonical: https://relays.to/.well-known/security.txt"
            in response.content.decode()
        )

    def test_get__short_public_cache(self, client):
        response = client.get(reverse("well_known:security-txt"))
        assert response.headers["Cache-Control"] == "public, max-age=300"


class TestRobotsTxtView:
    def test_get__returns_robots_txt(self, client):
        response = client.get(reverse("well_known:robots-txt"))
        assert response.status_code == 200
        assert "text/plain" in response["Content-Type"]
        body = response.content.decode()
        assert "User-agent: *" in body
        assert "Sitemap:" in body
        assert "/sitemap.xml" in body

    def test_get__short_public_cache(self, client):
        response = client.get(reverse("well_known:robots-txt"))
        assert response.headers["Cache-Control"] == "public, max-age=300"


class TestLlmsTxtView:
    def test_get__returns_llms_txt(self, client):
        response = client.get(reverse("well_known:llms-txt"))
        assert response.status_code == 200
        assert "text/plain" in response["Content-Type"]
        body = response.content.decode()
        assert body.startswith("# relay")
        assert "> B2B SaaS" in body
        assert "## Know how" in body
        assert "## Legal" in body
        assert "DMARC" in body
        assert "Imprint" in body

    def test_get__links_to_list_pages(self, client):
        response = client.get(reverse("well_known:llms-txt"))
        body = response.content.decode()
        assert reverse("docs:list") in body
        assert reverse("know_how:list") in body
        assert reverse("alternative_to:list") in body

    def test_get__omits_article_pages(self, client):
        response = client.get(reverse("well_known:llms-txt"))
        body = response.content.decode()
        assert reverse("docs:detail", args=["security"]) not in body
        assert reverse("know_how:detail", args=["dmarc"]) not in body
        assert reverse("alternative_to:detail", args=["ses"]) not in body

    def test_get__links_to_legal_pages(self, client):
        response = client.get(reverse("well_known:llms-txt"))
        body = response.content.decode()
        assert reverse("legal:imprint") + "?md" in body
        assert reverse("legal:terms") + "?md" in body
        assert reverse("legal:privacy") + "?md" in body

    def test_get__explains_markdown_access(self, client):
        response = client.get(reverse("well_known:llms-txt"))
        body = response.content.decode()
        assert "`?md`" in body
        assert "Accept: text/markdown" in body

    def test_get__omits_mcp_scopes_and_endpoint(self, client, settings):
        response = client.get(reverse("well_known:llms-txt"))
        body = response.content.decode()
        assert reverse("well_known:mcp-discovery") in body
        assert "scope" not in body.lower()
        assert settings.MCP_RESOURCE_URL not in body

    def test_get__includes_pricing(self, client, settings):
        response = client.get(reverse("well_known:llms-txt"))
        body = response.content.decode()
        assert "## Pricing" in body
        assert f"First {settings.FREE_MONTHLY_MESSAGES:,} emails free" in body
        assert f"€{settings.PRICE_PER_1000_MESSAGES:.2f} per 1,000 emails" in body


@pytest.mark.django_db
class TestSitemapIndexView:
    def test_get__returns_sitemap_index_xml(self, client):
        response = client.get(reverse("well_known:sitemap"))
        assert response.status_code == 200
        assert "application/xml" in response["Content-Type"]
        body = response.content.decode()
        assert "<sitemapindex" in body
        assert "</sitemapindex>" in body

    def test_get__short_public_cache(self, client):
        response = client.get(reverse("well_known:sitemap"))
        assert response.headers["Cache-Control"] == "public, max-age=300"

    def test_get__links_to_every_section(self, client):
        response = client.get(reverse("well_known:sitemap"))
        body = response.content.decode()
        for section in [
            "products",
            "legal",
            "docs",
            "know-how",
            "alternative-to",
            "station-log",
            "domain-check",
            "domain-check-results",
        ]:
            url = reverse("well_known:sitemap-section", kwargs={"section": section})
            assert url in body


class TestSitemapSectionView:
    def test_get__returns_sitemap_xml(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "know-how"})
        )
        assert response.status_code == 200
        assert "application/xml" in response["Content-Type"]
        body = response.content.decode()
        assert "<urlset" in body
        assert "<url>" in body
        assert "</url>" in body

    def test_get__short_public_cache(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "know-how"})
        )
        assert response.headers["Cache-Control"] == "public, max-age=300"

    def test_get__contains_product_pages(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "products"})
        )
        body = response.content.decode()
        assert body.count("<url>") == 2
        assert "/open-source/" in body

    def test_get__contains_know_how_articles(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "know-how"})
        )
        body = response.content.decode()
        assert "/know-how/dmarc/" in body
        assert "/know-how/spf/" in body

    def test_get__contains_legal_pages(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "legal"})
        )
        body = response.content.decode()
        assert "/legal/imprint/" in body
        assert "/legal/terms/" in body
        assert "/legal/privacy/" in body

    def test_get__contains_alternative_to_articles(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "alternative-to"})
        )
        body = response.content.decode()
        assert "/alternative-to/ses/" in body
        assert "/alternative-to/sendgrid/" in body

    def test_get__contains_docs_articles(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "docs"})
        )
        body = response.content.decode()
        assert "/docs/security/" in body
        assert "/docs/deliverability/" in body

    @pytest.mark.django_db
    def test_get__contains_domain_checks(self, client):
        apps.get_model("domains", "DomainCheck").objects.create(
            name="example.com",
            status="complete",
        )
        response = client.get(
            reverse(
                "well_known:sitemap-section",
                kwargs={"section": "domain-check-results"},
            )
        )
        body = response.content.decode()
        assert "/domain-check/example.com/" in body

    def test_get__unknown_section_returns_404(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "unknown"})
        )
        assert response.status_code == 404

    def test_get__includes_lastmod(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "docs"})
        )

        assert "<lastmod>" in response.content.decode()

    def test_get__sets_last_modified_header(self, client):
        response = client.get(
            reverse("well_known:sitemap-section", kwargs={"section": "legal"})
        )

        assert response.headers["Last-Modified"]


class TestIndexNowKeyView:
    def test_get__returns_the_configured_key(self, client, settings):
        settings.INDEXNOW_KEY = "secret"

        response = client.get(
            reverse("well_known:indexnow-key", kwargs={"key": "secret"})
        )

        assert response.status_code == 200
        assert "text/plain" in response["Content-Type"]
        assert response.content.decode() == "secret"

    def test_get__unknown_key_raises_404(self, rf, settings):
        settings.INDEXNOW_KEY = "secret"

        with pytest.raises(Http404):
            views.IndexNowKeyView.as_view()(rf.get("/guess.txt"), key="guess")
