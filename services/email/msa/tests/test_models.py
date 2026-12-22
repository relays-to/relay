import datetime as dt
import secrets
from unittest.mock import ANY, patch

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from accounts.models import Organization
from domains.models import Domain
from services.email.message.models import Transmission
from services.email.msa.models import (
    MsaCredential,
    OutgoingMessage,
    SuppressionEntry,
    TerminalStatusError,
)
from services.email.spam.client import VirusAction


def create_message(org, user, **kwargs):
    """Create an OutgoingMessage with the org's managed domain."""
    domain = Domain.objects.filter(org=org).first()  # noqa: multiple domains per org
    defaults = {
        "org": org,
        "rcpt_to": "bob@example.com",
        "mail_from": "alice@example.com",
        "domain": domain,
    }
    defaults.update(kwargs)
    return OutgoingMessage.objects.create(**defaults)


@pytest.mark.django_db
class TestOutgoingMessageStr:
    def test_str__shows_from_to_and_status(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(
            org, user, subject="Hello", status=OutgoingMessage.Status.PENDING
        )
        assert "alice@example.com" in str(message)
        assert "bob@example.com" in str(message)
        assert "pending" in str(message)


@pytest.mark.django_db
class TestOutgoingMessageDefaults:
    def test_status__defaults_to_pending(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user)
        assert message.status == OutgoingMessage.Status.PENDING

    def test_str__includes_message_and_status(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user)
        transmission = Transmission.objects.create(
            message=message,
            status=Transmission.Status.SENT,
            started_at=timezone.now(),
            finished_at=timezone.now(),
        )
        assert str(message) in str(transmission)
        assert "sent" in str(transmission)


@pytest.mark.django_db
class TestOutgoingMessageSave:
    def test_save__refuses_to_leave_a_final_status(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user, status=OutgoingMessage.Status.SANDBOXED)

        message.status = OutgoingMessage.Status.SENT

        with pytest.raises(TerminalStatusError):
            message.save(update_fields=["status"])

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.SANDBOXED

    def test_save__refuses_to_leave_a_final_status_on_a_full_write(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user, status=OutgoingMessage.Status.BOUNCED)

        message.status = OutgoingMessage.Status.PENDING

        with pytest.raises(TerminalStatusError):
            message.save()

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.BOUNCED

    def test_save__allows_a_late_bounce_report_to_bounce_a_sent_message(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user, status=OutgoingMessage.Status.SENT)

        message.status = OutgoingMessage.Status.BOUNCED
        message.save(update_fields=["status"])

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.BOUNCED

    def test_save__allows_a_late_bounce_report_to_bounce_a_failed_message(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user, status=OutgoingMessage.Status.FAILED)

        message.status = OutgoingMessage.Status.BOUNCED
        message.save(update_fields=["status"])

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.BOUNCED

    def test_save__allows_a_write_that_keeps_the_final_status(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user, status=OutgoingMessage.Status.SANDBOXED)

        message.subject = "Kept"
        message.save(update_fields=["subject", "status"])

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.SANDBOXED
        assert message.subject == "Kept"

    def test_save__allows_a_pending_message_to_move_on(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user)

        message.status = OutgoingMessage.Status.HELD
        message.save(update_fields=["status"])

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.HELD

    def test_save__refuses_a_second_status_change(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="o")
        message = create_message(org, user)

        message.status = OutgoingMessage.Status.HELD
        message.save(update_fields=["status"])

        message.status = OutgoingMessage.Status.SENT

        with pytest.raises(TerminalStatusError):
            message.save(update_fields=["status"])

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.HELD


@pytest.mark.django_db
class TestOutgoingMessageCanRelease:
    @pytest.mark.parametrize(
        ("status", "virus_action", "expected"),
        [
            (OutgoingMessage.Status.HELD, VirusAction.CLEAN, True),
            (OutgoingMessage.Status.HELD, VirusAction.INFECTED, False),
            (OutgoingMessage.Status.HELD, "", False),
            (OutgoingMessage.Status.PENDING, VirusAction.CLEAN, False),
        ],
    )
    def test_can_release__matches_status_and_virus_action(
        self, org, user, status, virus_action, expected
    ):
        message = create_message(org, user, status=status, virus_action=virus_action)

        assert message.can_release is expected


@pytest.mark.django_db
class TestOutgoingMessageRelease:
    def test_release__moves_held_clean_message_to_pending(self, org, user):
        message = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.CLEAN,
        )
        modified_at = message.modified_at

        assert OutgoingMessage.objects.filter(pk=message.pk).release() == 1

        message.refresh_from_db()
        assert message.status == OutgoingMessage.Status.PENDING
        assert message.modified_at > modified_at

    def test_release__ignores_messages_that_are_not_clean_spam_holds(self, org, user):
        infected = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.INFECTED,
        )
        unscanned = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
        )
        pending = create_message(
            org,
            user,
            status=OutgoingMessage.Status.PENDING,
            virus_action=VirusAction.CLEAN,
        )

        assert OutgoingMessage.objects.release() == 0

        for message in (infected, unscanned, pending):
            message.refresh_from_db()
        assert infected.status == OutgoingMessage.Status.HELD
        assert unscanned.status == OutgoingMessage.Status.HELD
        assert pending.status == OutgoingMessage.Status.PENDING

    def test_release__only_touches_the_selected_rows(self, org, user):
        selected = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.CLEAN,
        )
        other = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.CLEAN,
        )

        assert OutgoingMessage.objects.filter(pk=selected.pk).release() == 1

        selected.refresh_from_db()
        other.refresh_from_db()
        assert selected.status == OutgoingMessage.Status.PENDING
        assert other.status == OutgoingMessage.Status.HELD

    def test_release__enqueues_delivery_for_each_released_message(
        self, org, user, django_capture_on_commit_callbacks
    ):
        first = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.CLEAN,
        )
        second = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.CLEAN,
        )

        with (
            patch("services.email.msa.models.deliver_message") as task,
            django_capture_on_commit_callbacks(execute=True),
        ):
            assert OutgoingMessage.objects.release() == 2

        assert [enqueue_call.kwargs for enqueue_call in task.using.call_args_list] == [
            {"run_after": None},
            {"run_after": None},
        ]
        assert {
            enqueue_call.kwargs["message_id"]
            for enqueue_call in task.using.return_value.enqueue.call_args_list
        } == {str(first.pk), str(second.pk)}

    def test_release__keeps_the_requested_delivery_time(
        self, org, user, django_capture_on_commit_callbacks
    ):
        scheduled_at = timezone.now() + dt.timedelta(hours=2)
        message = create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.CLEAN,
            scheduled_at=scheduled_at,
        )

        with (
            patch("services.email.msa.models.deliver_message") as task,
            django_capture_on_commit_callbacks(execute=True),
        ):
            assert OutgoingMessage.objects.release() == 1

        task.using.assert_called_once_with(run_after=scheduled_at)
        task.using.return_value.enqueue.assert_called_once_with(
            message_id=str(message.pk)
        )

    def test_release__does_not_enqueue_when_nothing_matches(
        self, org, user, django_capture_on_commit_callbacks
    ):
        create_message(
            org,
            user,
            status=OutgoingMessage.Status.HELD,
            virus_action=VirusAction.INFECTED,
        )

        with (
            patch("services.email.msa.models.deliver_message") as task,
            django_capture_on_commit_callbacks(execute=True),
        ):
            assert OutgoingMessage.objects.release() == 0

        task.using.assert_not_called()


@pytest.mark.django_db
class TestMsaCredential:
    def test_type__defaults_to_smtp(self):
        org = Organization.objects.create(slug="o")
        credential, _ = MsaCredential.objects.create_with_key(org=org)
        assert credential.type == MsaCredential.Type.SMTP

    def test_inherits_credential__has_key_fields(self):
        org = Organization.objects.create(slug="o")
        credential, raw_key = MsaCredential.objects.create_with_key(
            org=org, name="prod"
        )
        assert credential.key_hash
        assert credential.key_prefix == raw_key[:4]
        assert credential.salt == "services.email.msa.models.MsaCredential"
        assert credential.org == org

    def test_str__shows_org_and_name(self):
        org = Organization.objects.create(slug="acme")
        credential, _ = MsaCredential.objects.create_with_key(org=org, name="prod")
        assert "acme" in str(credential)
        assert "prod" in str(credential)

    def test_set_key__stores_hash_and_prefix(self):
        credential = MsaCredential(org=Organization.objects.create(slug="o"))
        raw_key = secrets.token_urlsafe(15)
        credential.set_key(raw_key)
        assert credential.key_hash != raw_key
        assert credential.key_prefix == raw_key[:4]

    def test_verify_key__correct_key(self):
        org = Organization.objects.create(slug="o")
        credential, raw_key = MsaCredential.objects.create_with_key(
            org=org, name="test"
        )
        assert credential.last_used_at is None
        assert credential.verify_key(raw_key) is True
        credential.refresh_from_db()
        assert credential.last_used_at is not None

    def test_verify_key__wrong_key(self):
        org = Organization.objects.create(slug="o")
        credential, _ = MsaCredential.objects.create_with_key(org=org, name="test")
        assert credential.verify_key("wrong-key-12345678") is False

    def test_verify_key__wrong_key_keeps_last_used_at(self):
        org = Organization.objects.create(slug="o")
        credential, _ = MsaCredential.objects.create_with_key(org=org, name="test")
        credential.verify_key("wrong-key-12345678")
        credential.refresh_from_db()
        assert credential.last_used_at is None

    def test_hold__excluded_from_query(self, user, org):
        credential, raw_key = MsaCredential.objects.create_with_key(
            org=org, name="test"
        )
        credential.hold = True
        credential.save(update_fields=["hold"])
        queryset = MsaCredential.objects.select_related("org").filter(
            key_prefix=raw_key[:4],
            org__memberships__user__username=user.username,
            type__in=[MsaCredential.Type.SMTP, MsaCredential.Type.SMTP_IP],
            hold=False,
        )
        assert not queryset.exists()

    def test_hold__false_included_in_query(self, user, org):
        _credential, raw_key = MsaCredential.objects.create_with_key(
            org=org, name="test"
        )
        queryset = MsaCredential.objects.select_related("org").filter(
            key_prefix=raw_key[:4],
            org__memberships__user__username=user.username,
            type__in=[MsaCredential.Type.SMTP, MsaCredential.Type.SMTP_IP],
            hold=False,
        )
        assert queryset.exists()

    def test_create_with_key__returns_credential_and_raw_key(self):
        org = Organization.objects.create(slug="o")
        credential, raw_key = MsaCredential.objects.create_with_key(
            org=org, name="prod"
        )
        assert credential.pk is not None
        assert credential.key_prefix == raw_key[:4]
        assert credential.org == org
        assert credential.name == "prod"


@pytest.mark.django_db
class TestOutgoingMessageGetAbsoluteUrl:
    def test_get_absolute_url__returns_detail_url(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="acme")
        message = create_message(org, user)
        url = message.get_absolute_url()
        assert url is not None
        assert f"/org/{org.slug}/email/messages/{message.id}" in url


class TestTransmission:
    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            (Transmission.Status.SENT, "success"),
            (Transmission.Status.FAILED, "destructive"),
            (Transmission.Status.SOFT_BOUNCED, "warning"),
            (Transmission.Status.BOUNCED, "destructive"),
            (Transmission.Status.RETRY, "outline"),
        ],
    )
    def test_status_badge_variant__maps_status_to_variant(self, status, expected):
        assert Transmission(status=status).status_badge_variant == expected

    @pytest.mark.django_db
    def test_exit__records_metrics(self, org, user):
        message = create_message(org, user)
        attributes = {"status": Transmission.Status.SENT}

        with (
            patch("sentry_sdk.metrics.count") as count,
            patch("sentry_sdk.metrics.distribution") as distribution,
            Transmission(message=message, status=Transmission.Status.SENT),
        ):
            pass

        count.assert_called_once_with("email_transmission", 1, attributes=attributes)
        distribution.assert_called_once_with(
            "email_transmission_duration",
            ANY,
            unit="second",
            attributes=attributes,
        )

    @pytest.mark.django_db
    def test_enter__starts_span(self, org, user):
        message = create_message(org, user)
        with (
            patch("sentry_sdk.start_span") as start_span,
            Transmission(message=message, status=Transmission.Status.SENT),
        ):
            pass

        start_span.assert_called_once_with(
            name="transmission", attributes={"sentry.op": "transmission"}
        )
        assert start_span.return_value.name == "sent"
        start_span.return_value.set_attribute.assert_called_once_with(
            "timing.duration_secs", ANY
        )
        start_span.return_value.__exit__.assert_called_once_with(None, None, None)

    def test_exit__finishes_span_without_message(self):
        transmission = Transmission()
        with (
            patch("sentry_sdk.start_span") as start_span,
            pytest.raises(RuntimeError),
            transmission,
        ):
            raise RuntimeError

        start_span.return_value.set_attribute.assert_not_called()
        start_span.return_value.__exit__.assert_called_once()


class TestMsaCredentialRepr:
    def test_repr__returns_pk(self):
        assert repr(MsaCredential(pk=1)) == "<MsaCredential 1>"


class TestSuppressionEntryRepr:
    def test_repr__returns_pk(self):
        assert repr(SuppressionEntry(pk=1)) == "<SuppressionEntry 1>"
