import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.urls import reverse
from django_letter.notifications import Notification
from django_letter.notifications.models import NotificationPreference

from accounts.models import Membership, Organization, UserPreference


class TestOrganization:
    @pytest.mark.parametrize(
        "slug",
        ["ACME", "acme.example", "acme--inc", "-acme", "acme-", "a" * 64],
    )
    def test_save__rejects_non_dns_slug(self, slug):
        with pytest.raises(ValidationError):
            Organization(slug=slug).save()

    @pytest.mark.django_db
    def test_str__returns_slug(self):
        org = Organization.objects.create(slug="acme-inc")
        assert str(org) == "acme-inc"

    @pytest.mark.django_db
    def test_members__uses_membership_through(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="acme")
        Membership.objects.create(org=org, user=user, role=Membership.Role.ADMIN)
        assert user in org.members.all()
        assert user.organizations.filter(pk=org.pk).exists()

    @pytest.mark.django_db
    def test_get_absolute_url__returns_detail_url(self):
        org = Organization.objects.create(slug="acme")
        assert org.get_absolute_url() == reverse(
            "accounts:org-home", kwargs={"org_slug": "acme"}
        )

    @pytest.mark.django_db
    def test_save__enables_billing_for_a_free_organization(self):
        org = Organization.objects.create(slug="acme", is_free=True)

        assert org.billing_is_active is True

    @pytest.mark.django_db
    def test_save__enables_billing_on_a_partial_free_organization_save(self):
        org = Organization.objects.create(slug="acme")
        org.is_free = True
        org.save(update_fields=["is_free"])

        org.refresh_from_db()
        assert org.billing_is_active is True


@pytest.mark.django_db
class TestOrganizationQuerySet:
    def test_create_personal__slugifies_a_github_login(self):
        user = User.objects.create_user(username="New-Bie")

        org = Organization.objects.create_personal(user)

        assert org.slug == "new-bie"

    def test_create_personal__suffixes_a_taken_slug(self):
        user = User.objects.create_user(username="New-Bie")
        Organization.objects.create(slug="new-bie")

        org = Organization.objects.create_personal(user)

        assert org.slug == "new-bie-1"


@pytest.mark.django_db
class TestMembership:
    def test_str__includes_user_org_and_role(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="acme")
        membership = Membership.objects.create(
            org=org, user=user, role=Membership.Role.ADMIN
        )
        assert "alice" in str(membership)
        assert "acme" in str(membership)
        assert "admin" in str(membership)

    def test_unique_constraint__one_membership_per_org(self):
        user = User.objects.create_user(username="alice", email="a@example.com")
        org = Organization.objects.create(slug="acme")
        Membership.objects.create(org=org, user=user, role=Membership.Role.ADMIN)
        with pytest.raises(IntegrityError):
            Membership.objects.create(org=org, user=user, role=Membership.Role.WRITE)


@pytest.mark.django_db
class TestMembershipQuerySet:
    DEFAULT_NOTIFICATION = Notification("test-notifiable", "Test notification")
    OPT_IN_NOTIFICATION = Notification("test-opt-in", "Test opt-in", default=False)

    def test_for_notification__yields_every_reachable_member(
        self, org, user, other_user
    ):
        Membership.objects.create(org=org, user=other_user)

        assert [
            membership.user.email
            for membership in Membership.objects.filter(org=org).for_notification(
                self.DEFAULT_NOTIFICATION
            )
        ] == ["alice@example.com", "bob@example.com"]

    def test_for_notification__skips_a_disabled_notification(
        self, org, user, other_user
    ):
        Membership.objects.create(org=org, user=other_user)
        NotificationPreference.objects.create(
            email_hash=NotificationPreference._meta.get_field("email_hash").hash_email(
                user.email
            ),
            slug=self.DEFAULT_NOTIFICATION.slug,
            enabled=False,
        )

        assert [
            membership.user.email
            for membership in Membership.objects.filter(org=org).for_notification(
                self.DEFAULT_NOTIFICATION
            )
        ] == ["bob@example.com"]

    def test_for_notification__includes_only_opted_in_members(
        self, org, user, other_user
    ):
        Membership.objects.create(org=org, user=other_user)
        NotificationPreference.objects.create(
            email_hash=NotificationPreference._meta.get_field("email_hash").hash_email(
                user.email
            ),
            slug=self.OPT_IN_NOTIFICATION.slug,
            enabled=True,
        )

        assert [
            membership.user.email
            for membership in Membership.objects.filter(org=org).for_notification(
                self.OPT_IN_NOTIFICATION
            )
        ] == ["alice@example.com"]

    def test_for_notification__skips_members_without_a_usable_address(
        self, org, other_user
    ):
        other_user.is_active = False
        other_user.save(update_fields=["is_active"])
        Membership.objects.create(org=org, user=other_user)
        Membership.objects.create(
            org=org, user=User.objects.create_user(username="carol", email="")
        )

        assert [
            membership.user.email
            for membership in Membership.objects.filter(org=org).for_notification(
                self.DEFAULT_NOTIFICATION
            )
        ] == ["alice@example.com"]


class TestMembershipRepr:
    def test_repr__returns_pk(self):
        assert repr(Membership(pk=1)) == "<Membership 1>"


class TestUserPreference:
    def test_time_zone__defaults_to_the_service_time_zone(self):
        assert UserPreference().time_zone == settings.TIME_ZONE

    @pytest.mark.django_db
    def test_str__includes_user_and_time_zone(self, user):
        preference = UserPreference.objects.create(user=user, time_zone="Europe/Berlin")

        assert str(preference) == "alice / Europe/Berlin"

    def test_repr__returns_pk(self):
        assert repr(UserPreference(pk=1)) == "<UserPreference 1>"
