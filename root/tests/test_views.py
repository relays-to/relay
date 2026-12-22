import hashlib
from inspect import iscoroutinefunction
from urllib.parse import unquote

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.conf import settings
from django.core.cache import cache
from django.db import connections
from django.http import HttpResponse
from django.template import engines
from django.test import RequestFactory
from django.urls import reverse
from django.utils.module_loading import import_string

from abstract.open_graph import signer
from root.views import HomeView, OpenGraphImageView


class TestHomeView:
    def test_get_context_data__nameservers_from_host(self, settings):
        settings.ALLOWED_HOSTS = ["my.platform.com", "localhost", "localhost:8000"]
        view = HomeView()
        view.request = RequestFactory().get("/", HTTP_HOST="my.platform.com")
        context = view.get_context_data()
        assert context["nameservers"] == ["ns1.my.platform.com", "ns2.my.platform.com"]

    def test_get_context_data__strips_port_from_host(self, settings):
        settings.ALLOWED_HOSTS = ["localhost", "localhost:8000"]
        view = HomeView()
        view.request = RequestFactory().get("/", HTTP_HOST="localhost:8000")
        context = view.get_context_data()
        assert context["nameservers"] == ["ns1.localhost", "ns2.localhost"]


class TestOpenGraphImageView:
    def test_get__returns_a_png(self, client):
        response = client.get(
            reverse("og-image"),
            {"signature": signer.sign("Message log")},
        )

        assert response.status_code == 200
        assert response.headers["Content-Type"] == "image/png"
        assert response.content.startswith(b"\x89PNG\r\n\x1a\n")

    def test_get__sets_a_public_cache_control_header(self, client):
        response = client.get(
            reverse("og-image"),
            {"signature": signer.sign("Message log")},
        )

        assert (
            response.headers["Cache-Control"] == "public, max-age=86400, s-maxage=86400"
        )

    def test_get__rejects_an_unsigned_title(self, client):
        response = client.get(reverse("og-image"), {"title": "Message log"})

        assert response.status_code == 404

    def test_get__rejects_a_forged_signature(self, client):
        response = client.get(reverse("og-image"), {"signature": "Message log"})

        assert response.status_code == 404

    @pytest.mark.parametrize("title", ["", "   "])
    def test_get__rejects_a_blank_title(self, client, title):
        response = client.get(
            reverse("og-image"),
            {"signature": signer.sign(title)},
        )

        assert response.status_code == 404

    def test_get__truncates_a_long_title(self, client):
        response = client.get(
            reverse("og-image"),
            {"signature": signer.sign("A" * 200)},
        )

        assert response.status_code == 200
        title = "A" * OpenGraphImageView.MAX_TITLE_LENGTH
        key = f"open_graph:title:{hashlib.sha256(title.encode()).hexdigest()}"
        assert cache.get(key)


class TestHomeViewBrandCard:
    def test_get__uses_the_static_brand_card(self, client):
        content = client.get(reverse("home")).content.decode()

        assert 'property="og:image"' in content
        assert "img/og-image" in content


class TestPageCard:
    def test_get__uses_a_signed_title_card(self, client):
        page = client.get(reverse("docs:list"))
        content = page.content.decode()

        signature = content.split("/og.png?signature=")[1].split('"')[0]

        assert "img/og-image" not in content
        assert client.get(f"/og.png?signature={signature}").status_code == 200


@pytest.mark.django_db
class TestNotificationSettingsView:
    def test_get__uses_a_notifications_share_card(self, admin_client):
        content = admin_client.get(
            reverse("django_letter_notifications:settings")
        ).content.decode()

        signature = content.split("/og.png?signature=")[1].split('"')[0]

        assert signer.unsign(unquote(signature)) == "Notifications"


class TestHomeViewRender:
    def test_get__renders_for_anonymous(self, client):
        response = client.get("/")
        assert response.status_code == 200

    @pytest.mark.django_db
    def test_get__renders_for_authenticated(self, admin_client):
        response = admin_client.get("/")
        assert response.status_code == 200


class TestHomeViewPricing:
    def test_get__shows_the_configured_free_tier(self, client, settings):
        settings.FREE_MONTHLY_MESSAGES = 2000

        text = " ".join(client.get("/").content.decode().split())

        assert "First 2,000 emails free every month" in text
        assert 'min="2000"' in text
        assert 'value="2000"' in text
        assert '<span id="price-volume">2,000</span>' in text

    def test_get__shows_a_changed_price(self, client, settings):
        settings.PRICE_PER_1000_MESSAGES = 2.5

        text = " ".join(client.get("/").content.decode().split())

        assert "First 1,000 emails free, then €2.50 / 1,000 emails." in text
        assert 'data-per-thousand="2.5"' in text


class TestPublicChrome:
    """Guard public pages from session access and Vary: Cookie."""

    PUBLIC_URLS = [
        "/",
        "/docs/security/",
        "/legal/imprint/",
    ]

    def test_get__short_public_cache(self, client):
        for url in self.PUBLIC_URLS:
            response = client.get(url)
            assert (
                response.headers["Cache-Control"]
                == "public, max-age=5, s-maxage=60, must-revalidate"
            )

    def test_get__no_vary_cookie(self, client):
        for url in self.PUBLIC_URLS:
            response = client.get(url)
            assert response.status_code == 200
            assert "Cookie" not in (response.headers.get("Vary") or "")

    @pytest.mark.django_db
    def test_get__no_vary_cookie_when_authenticated(self, admin_client):
        for url in self.PUBLIC_URLS:
            response = admin_client.get(url)
            assert response.status_code == 200
            assert "Cookie" not in (response.headers.get("Vary") or "")

    @staticmethod
    def track_queries(request):
        """Return the SQL statements executed while calling `request()`."""
        queries = []

        def tracker(execute, sql, params, many, context):
            queries.append(sql)
            return execute(sql, params, many, context)

        wrappers = [alias.execute_wrapper(tracker) for alias in connections.all()]
        for wrapper in wrappers:
            wrapper.__enter__()
        request()
        for wrapper in wrappers:
            wrapper.__exit__(None, None, None)
        return queries

    def test_get__no_queries(self, client):
        for url in self.PUBLIC_URLS:
            queries = self.track_queries(lambda url=url: client.get(url))
            assert not queries, f"{url} ran {len(queries)} queries"

    @pytest.mark.django_db
    def test_get__no_queries_when_authenticated(self, admin_client):
        for url in self.PUBLIC_URLS:
            queries = self.track_queries(lambda url=url: admin_client.get(url))
            assert not queries, f"{url} ran {len(queries)} queries"

    def test_get__renders_static_chrome(self, client):
        for url in self.PUBLIC_URLS:
            body = client.get(url).content.decode()
            assert 'id="toaster"' not in body
            assert "gravatar.com" not in body
        response = client.get("/docs/security/")
        body = response.content.decode()
        assert reverse("accounts:org-start") in body

    @pytest.mark.django_db
    def test_get__renders_static_chrome_when_authenticated(self, admin_client):
        for url in self.PUBLIC_URLS:
            body = admin_client.get(url).content.decode()
            assert 'id="toaster"' not in body
            assert "gravatar.com" not in body
        response = admin_client.get("/docs/security/")
        body = response.content.decode()
        assert reverse("accounts:org-start") in body


class TestNoIO:
    """Guard against eager database access in middleware and context processors."""

    def create_middleware_chain(self, get_response):
        """
        Wrap `get_response` with every configured middleware in settings order.

        Mirrors Django's `BaseHandler.load_middleware`, because middleware that
        only speak async, such as `ServeStaticMiddleware`, need an awaitable
        handler and a sync bridge at the top of the stack.
        """
        handler = get_response
        handler_is_async = iscoroutinefunction(get_response)
        for middleware_path in reversed(settings.MIDDLEWARE):
            middleware_class = import_string(middleware_path)
            if not handler_is_async and getattr(middleware_class, "sync_capable", True):
                middleware_is_async = False
            else:
                middleware_is_async = getattr(middleware_class, "async_capable", False)
            if middleware_is_async and not handler_is_async:
                handler = sync_to_async(handler, thread_sensitive=True)
            elif not middleware_is_async and handler_is_async:
                handler = async_to_sync(handler)
            handler = middleware_class(handler)
            handler_is_async = middleware_is_async
        if handler_is_async:
            handler = async_to_sync(handler)
        return handler

    def test_middleware_chain__does_not_touch_db(self, rf, django_db_blocker):
        request = rf.get("/")

        def get_response(request):
            return HttpResponse(b"", status=200)

        handler = self.create_middleware_chain(get_response)
        with django_db_blocker.block():
            try:
                handler(request)
            except RuntimeError:
                pytest.fail("Middleware performed I/O during request processing")

    @pytest.mark.parametrize(
        "context_processor",
        [*backend.engine.template_context_processors for backend in engines.all()],
    )
    def test_context_processors__do_not_touch_db(
        self, context_processor, rf, django_db_blocker
    ):
        request = rf.get("/")

        def get_response(request):
            return HttpResponse(b"", status=200)

        handler = self.create_middleware_chain(get_response)
        handler(request)

        with django_db_blocker.block():
            try:
                context_processor(request)
            except RuntimeError:
                pytest.fail(
                    f"Context processor {context_processor.__module__}."
                    f"{context_processor.__name__} performed I/O"
                )
            except AttributeError as error:
                pytest.fail(
                    f"Context processor {context_processor.__module__}."
                    f"{context_processor.__name__} "
                    f"eagerly accessed request attribute: {error}"
                )
