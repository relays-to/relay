import re

from django.urls import reverse

from alternative_to.content import AlternativeToContent
from captains_log.content import CaptainsLogContent
from docs.content import DocsContent
from docs.views import DocsDetailView
from know_how.content import KnowHowContent

LEGAL_SLUGS = frozenset({"imprint", "terms", "privacy"})
MERMAID_TAG = re.compile(r'src="[^"]*abstract/mermaid-[^"]+\.js"')


class TestSlugUniqueness:
    def test_slugs__unique_across_markdown_apps(self):
        """Reject a slug that two markdown apps claim."""
        other_slugs = (
            {path.stem for path in AlternativeToContent.docs_dir.glob("*.md")}
            | {path.stem for path in KnowHowContent.docs_dir.glob("*.md")}
            | {path.stem for path in CaptainsLogContent.docs_dir.glob("*.md")}
            | LEGAL_SLUGS
        )
        assert DocsContent.slugs.isdisjoint(other_slugs)
        assert list(DocsContent.docs_dir.glob("*.md"))


class TestGetArticles:
    def test_get_articles__returns_sorted_articles(self):
        slugs = [slug for slug, _ in DocsContent.get_articles()]
        assert slugs == sorted(slugs)
        assert "security" in slugs
        assert "deliverability" in slugs

    def test_get_articles__each_has_title_and_description(self):
        for slug, metadata in DocsContent.get_articles():
            assert metadata["name"]
            assert metadata.get("description")
            assert metadata["author"]
            assert slug


class TestDocsListView:
    def test_get__renders_list(self, client):
        response = client.get(reverse("docs:list"))
        assert response.status_code == 200
        assert "articles" in response.context
        slugs = [article["slug"] for article in response.context["articles"]]
        assert slugs == sorted(DocsContent.slugs)


class TestDocsDetailView:
    def test_get__renders_article(self, client):
        response = client.get(reverse("docs:detail", args=["security"]))
        assert response.status_code == 200
        assert "markdown_template" in response.context
        assert response.context["markdown_template"] == "security.md"

    def test_get__renders_the_sending_mermaid_diagram(self, client):
        response = client.get(reverse("docs:detail", args=["sending"]))
        content = response.content.decode()
        assert '<pre class="mermaid">' in content
        assert MERMAID_TAG.search(content)

    def test_get__renders_the_reputation_mermaid_diagram(self, client):
        response = client.get(reverse("docs:detail", args=["reputation"]))
        content = response.content.decode()
        assert '<pre class="mermaid">' in content
        assert MERMAID_TAG.search(content)

    def test_get__renders_the_deliverability_mermaid_diagram(self, client):
        response = client.get(reverse("docs:detail", args=["deliverability"]))
        content = response.content.decode()
        assert '<pre class="mermaid">' in content
        assert MERMAID_TAG.search(content)

    def test_get__renders_the_domain_monitoring_links(self, client):
        response = client.get(reverse("docs:detail", args=["domains"]))
        content = response.content.decode()
        domain_check_url = reverse("domain_check:list")
        assert response.status_code == 200
        assert '<a href="#monitor-your-domain">Monitor your domain</a>' in content
        assert '<a href="#monitor-a-domain-from-the-free-checker">' in content
        assert f'<a href="{domain_check_url}">domain check</a>' in content

    def test_get__not_found(self, client):
        response = client.get(reverse("docs:detail", args=["nonexistent"]))
        assert response.status_code == 404

    def test_get_title__returns_article_title(self, rf):
        request = rf.get("/docs/security/")
        request.resolver_match = type(
            "Match",
            (),
            {"kwargs": {"slug": "security"}},
        )()
        assert DocsDetailView.get_title(request) == "Security"

    def test_get__includes_meta_description(self, client):
        response = client.get(reverse("docs:detail", args=["security"]))
        assert response.context["meta_description"]

    def test_get__returns_markdown_when_accept_header(self, client):
        response = client.get(
            reverse("docs:detail", args=["security"]),
            HTTP_ACCEPT="text/markdown",
        )
        assert response.status_code == 200
        assert "text/markdown" in response["Content-Type"]
        body = response.content.decode()
        assert "# Security" in body
        assert "GitHub OAuth" in body

    def test_get__returns_markdown_with_url_param(self, client):
        response = client.get(reverse("docs:detail", args=["security"]) + "?md=1")
        assert response.status_code == 200
        assert "text/markdown" in response["Content-Type"]
        body = response.content.decode()
        assert "# Security" in body

    def test_get__returns_html_without_accept_header(self, client):
        response = client.get(reverse("docs:detail", args=["security"]))
        assert response.status_code == 200
        assert "text/html" in response["Content-Type"]

    def test_get__markdown_strips_frontmatter(self, client):
        response = client.get(
            reverse("docs:detail", args=["security"]),
            HTTP_ACCEPT="text/markdown",
        )
        body = response.content.decode()
        assert not body.startswith("---\n")
        assert "name:" not in body


class TestMarkdownConditionalGetMixin:
    def test_get__sets_last_modified_and_etag(self, client):
        response = client.get(reverse("docs:detail", args=["security"]))
        assert response.headers["Last-Modified"]
        assert response.headers["ETag"]

    def test_get__answers_matching_etag_with_304(self, client):
        url = reverse("docs:detail", args=["security"])
        etag = client.get(url).headers["ETag"]

        response = client.get(url, HTTP_IF_NONE_MATCH=etag)

        assert response.status_code == 304

    def test_get__gives_markdown_its_own_etag(self, client):
        url = reverse("docs:detail", args=["security"])
        html_etag = client.get(url).headers["ETag"]
        markdown_etag = client.get(url, HTTP_ACCEPT="text/markdown").headers["ETag"]

        assert html_etag != markdown_etag

    def test_list__sets_last_modified(self, client):
        response = client.get(reverse("docs:list"))

        assert response.headers["Last-Modified"]

    def test_legal__sets_last_modified(self, client):
        response = client.get(reverse("legal:terms"))

        assert response.headers["Last-Modified"]
