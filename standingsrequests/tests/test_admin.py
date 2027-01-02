import datetime as dt
from http import HTTPStatus
from unittest.mock import patch

from django.urls import reverse
from django.utils.timezone import now
from eveuniverse.tests.testdata.factories_2 import EveEntityCharacterFactory

from app_utils.testdata_factories import UserMainFactory
from app_utils.testing import NoSocketsTestCase

from standingsrequests.models import ContactLabel, RequestLogEntry
from standingsrequests.tests.factories import (
    ContactCharacterFactory,
    ContactSetFactory,
    StandingRequestCharacterFactory,
    StandingRevocationCharacterFactory,
    UserMainApproverFactory,
)


class TestContactAdmin(NoSocketsTestCase):
    def setUp(self):
        self.client.force_login(UserMainFactory(is_staff=True, is_superuser=True))

    def test_should_show_empty_list_when_no_contact_set(self):
        # when
        response = self.client.get(
            reverse("admin:standingsrequests_contact_changelist")
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(response.context["cl"].queryset.exists())

    def test_should_show_contacts_and_labels_of_newest_contact_set_only(self):
        # given
        newest = ContactSetFactory(date=now())
        oldest = ContactSetFactory(date=now() - dt.timedelta(hours=1))
        contacts = {}
        for label_id, contact_set in enumerate([newest, oldest], start=1):
            contact = ContactCharacterFactory(contact_set=contact_set)
            label = ContactLabel.objects.create(
                contact_set=contact_set, label_id=label_id, name=f"label {label_id}"
            )
            contact.labels.add(label)
            contacts[contact_set.pk] = contact

        # when
        response = self.client.get(
            reverse("admin:standingsrequests_contact_changelist")
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        changelist = response.context["cl"]
        self.assertEqual(list(changelist.queryset), [contacts[newest.pk]])
        labels = next(
            spec.lookup_choices
            for spec in changelist.filter_specs
            if getattr(spec, "parameter_name", "") == "label"
        )
        self.assertEqual(labels, [(1, "label 1")])


class TestRequestLogEntryAdmin(NoSocketsTestCase):
    @patch("standingsrequests.managers.create_eve_entities")
    def test_should_show_entry_of_revocation_without_user(
        self, mock_create_eve_entities
    ):
        # given
        RequestLogEntry.objects.create_from_standing_request(
            StandingRevocationCharacterFactory(user=None),
            RequestLogEntry.Action.CONFIRMED,
            UserMainApproverFactory(),
        )
        self.client.force_login(UserMainFactory(is_staff=True, is_superuser=True))

        # when
        response = self.client.get(
            reverse("admin:standingsrequests_requestlogentry_changelist")
        )

        # then
        self.assertContains(response, '<td class="field-_requested_by">deleted</td>')


class TestAdminWithDeletedManager(NoSocketsTestCase):
    @patch("standingsrequests.managers.create_eve_entities")
    def test_should_show_lists(self, mock_create_eve_entities):
        # given
        manager = UserMainApproverFactory()
        for factory in [
            StandingRequestCharacterFactory,
            StandingRevocationCharacterFactory,
        ]:
            obj = factory(action_by=manager, action_date=now())
            EveEntityCharacterFactory(id=obj.contact_id)
            RequestLogEntry.objects.create_from_standing_request(
                obj, RequestLogEntry.Action.CONFIRMED, manager
            )
        manager.delete()
        self.client.force_login(UserMainFactory(is_staff=True, is_superuser=True))

        for model_name in ["standingrequest", "standingrevocation", "requestlogentry"]:
            with self.subTest(model_name=model_name):
                # when
                response = self.client.get(
                    reverse(f"admin:standingsrequests_{model_name}_changelist")
                )

                # then
                self.assertEqual(response.status_code, HTTPStatus.OK)
                self.assertTrue(response.context["cl"].queryset.exists())
