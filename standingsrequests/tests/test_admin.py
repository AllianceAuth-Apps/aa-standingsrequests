import datetime as dt
from http import HTTPStatus

from django.urls import reverse
from django.utils.timezone import now

from app_utils.testdata_factories import UserMainFactory
from app_utils.testing import NoSocketsTestCase

from standingsrequests.models import ContactLabel
from standingsrequests.tests.factories import ContactCharacterFactory, ContactSetFactory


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
