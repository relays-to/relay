from django.utils.translation import gettext_lazy as _

from abstract.views import MarkdownView

from .content import LegalContent


class LegalView(MarkdownView):
    """Render a legal page with the service contact details."""

    parent = "home"
    content = LegalContent

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | {
            "site_name": "relay",
            "contact_email": "postmaster@relays.to",
        }


class ImprintView(LegalView):
    title = _("imprint")
    markdown_template = "imprint.md"
    description = _(
        "Legal notice, service provider details, and contact information for relay."
    )


class TermsView(LegalView):
    title = _("terms of service")
    markdown_template = "terms.md"
    description = _(
        "The terms that govern your use of relay, the email infrastructure "
        "service for developers."
    )


class PrivacyView(LegalView):
    title = _("privacy policy")
    markdown_template = "privacy.md"
    description = _(
        "How relay handles your data: storage location, retention periods, "
        "and your rights."
    )
