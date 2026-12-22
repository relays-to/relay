from django.db import models
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.csp import CSP, build_policy
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views import generic
from django.views.decorators.clickjacking import xframe_options_sameorigin

from abstract.views import ConditionalGetMixin, NoStoreCacheMixin
from accounts.views import OrganizationScopedView
from kms.models import Certificate

from .charts import MessageChart
from .models import Message
from .preview import MessagePreview, images


class MessageListView(OrganizationScopedView, NoStoreCacheMixin, generic.ListView):
    """Display a merged timeline of inbound and outbound messages."""

    context_object_name = "messages"
    paginate_by = 50
    title = _("Message log")
    parent = "accounts:org-home"

    class Direction(models.TextChoices):
        ALL = "all", _("all")
        SENT = "sent", _("sent")
        RECEIVED = "received", _("received")

    def get_queryset(self):
        queryset = Message.objects.filter(org=self.org).select_related(
            "org",
            "content_type",
            "outgoingmessage",
        )
        direction = self.request.GET.get("direction", self.Direction.ALL)
        match direction:
            case self.Direction.SENT:
                queryset = queryset.filter(content_type__model="outgoingmessage")
            case self.Direction.RECEIVED:
                queryset = queryset.filter(incomingmessage__isnull=False)
        if email := self.request.GET.get("email"):
            queryset = queryset.filter(
                Q(mail_from__icontains=email) | Q(rcpt_to__icontains=email)
            )
        if status := self.request.GET.get("status"):
            queryset = queryset.filter(
                Q(outgoingmessage__status=status) | Q(incomingmessage__status=status)
            )
        return queryset

    def get_chart(self, direction):
        """Return the title and chart of the messages the filters select."""
        messages = self.get_queryset()
        match direction:
            case self.Direction.SENT:
                model_names = [MessageChart.KIND_MODEL_NAMES["outgoing"]]
                title = _("outgoing messages by status")
            case self.Direction.RECEIVED:
                model_names = [MessageChart.KIND_MODEL_NAMES["incoming"]]
                title = _("incoming messages by status")
            case _:
                return (
                    _("outgoing and incoming messages by status"),
                    MessageChart.create_direction_chart(messages),
                )
        return title, MessageChart.create_kind_charts(messages, model_names)[0]

    def get_context_data(self, **kwargs):
        email = self.request.GET.get("email", "")
        status = self.request.GET.get("status", "")
        direction = self.request.GET.get("direction", self.Direction.ALL)
        status_choices = Message.status_choices()
        try:
            direction_label = self.Direction(direction).label
        except ValueError:
            direction_label = self.Direction.ALL.label
        chart_title, chart = self.get_chart(direction)
        return super().get_context_data(**kwargs) | {
            "direction": direction,
            "email": email,
            "status": status,
            "status_choices": status_choices,
            "status_label": dict(status_choices).get(status, ""),
            "direction_label": direction_label,
            "chart_title": chart_title,
            "chart": chart,
        }


class MessageDetailView(
    OrganizationScopedView,
    ConditionalGetMixin,
    generic.DetailView,
):
    """Render the shared message detail page: timeline, headers, and body."""

    context_object_name = "message"
    parent = "message:message-list"

    def get_page_title(self):
        """Name the breadcrumb and share card after the message subject."""
        return self.object.subject or super().get_page_title()

    def get_object(self, queryset=None):
        return get_object_or_404(queryset or self.get_queryset(), pk=self.kwargs["pk"])

    def get_timings(self, message):
        self.transmissions = message.transmissions.select_related("tls_certificate")
        return (
            *timing
            for timing in (
                self.transmissions,
                message.spamcheck_set.select_related("message"),
            )
        )

    def get_delivery_summary(self, message, transmissions):
        """
        Return the attempts, the last finish, and the elapsed delivery time.

        The elapsed time runs from the moment relay stored the message, so a
        message that waited in the queue before its accepted attempt reads as
        the user experienced it.
        """
        if not transmissions:
            return {}
        last_finished_at = max(item.finished_at for item in transmissions)
        return {
            "delivery_attempts": len(transmissions),
            "delivery_finished_at": last_finished_at,
            "delivery_duration": last_finished_at - message.created_at,
        }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        message = self.object
        headers = message.parsed_headers
        timings = self.get_timings(message)
        transmissions = list(self.transmissions)
        return (
            context
            | {
                "headers": headers,
                "received": [
                    value for name, value in headers if name.lower() == "received"
                ],
                "body": message.text_body,
                "has_html_body": bool(message.html_body),
                "body_url": message.get_body_url(),
                "transmissions": transmissions,
                "timeline": sorted(
                    (timing.event for timing in timings),
                    key=lambda event: event["start"],
                ),
            }
            | self.get_delivery_summary(message, transmissions)
        )


@method_decorator(xframe_options_sameorigin, name="get")
class MessageBodyView(OrganizationScopedView, NoStoreCacheMixin, generic.View):
    """Serve the HTML body of a message to a sandboxed frame."""

    # A message body is mail from the outside. Keep the styles, block the rest.
    CONTENT_SECURITY_POLICY = {
        "default-src": [CSP.NONE],
        "script-src": [CSP.NONE],
        "connect-src": [CSP.NONE],
        "frame-src": [CSP.NONE],
        "object-src": [CSP.NONE],
        "style-src": [CSP.UNSAFE_INLINE],
        # The images the message carries are allowed, the remote ones per client.
        "img-src": ["data:", "http:", "https:"],
        "form-action": [CSP.NONE],
        "base-uri": [CSP.NONE],
        "frame-ancestors": [CSP.SELF],
        "sandbox": True,
    }
    # Blocking the downloads a tracking pixel needs stops every remote image.
    BLOCKED_CONTENT_SECURITY_POLICY = CONTENT_SECURITY_POLICY | {"img-src": ["data:"]}

    def get(self, request, *args, **kwargs):
        message = get_object_or_404(
            Message.objects.filter(org=self.org), pk=self.kwargs["pk"]
        )
        preview = MessagePreview.from_query(request.GET)
        response = HttpResponse(
            preview.render(
                message.html_body,
                images.collect_inline_images(message.parsed_email()),
            ),
            content_type="text/html; charset=utf-8",
        )
        policy = (
            self.BLOCKED_CONTENT_SECURITY_POLICY
            if preview.block_images
            else self.CONTENT_SECURITY_POLICY
        )
        response.headers[str(CSP.HEADER_ENFORCE)] = build_policy(policy)
        return response


class CertificateDetailView(
    OrganizationScopedView, NoStoreCacheMixin, generic.DetailView
):
    """Display the X.509 metadata of a certificate a server presented."""

    context_object_name = "certificate"
    template_name = "message/certificate_detail.html"
    title = _("Certificate")
    parent = "message:message-list"
    pk_url_kwarg = "fingerprint"

    def get_queryset(self):
        fingerprints = set(
            Certificate.objects.filter(
                transmissions__message__org=self.org
            ).values_list("fingerprint", flat=True)
        )
        level = fingerprints
        for _depth in range(Certificate.MAX_CHAIN_DEPTH):
            level = set(
                Certificate.objects.filter(
                    issued_certificates__fingerprint__in=level
                ).values_list("fingerprint", flat=True)
            )
            if level.issubset(fingerprints):
                break
            fingerprints |= level
        return Certificate.objects.filter(fingerprint__in=fingerprints)
