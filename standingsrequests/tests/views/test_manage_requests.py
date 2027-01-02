import datetime as dt
from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.forms.models import model_to_dict
from django.http import Http404
from django.test import RequestFactory
from django.urls import reverse
from django.utils.timezone import now
from esi.exceptions import ESIErrorLimitException, HTTPServerError
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCharacterFactory,
)

from app_utils.testdata_factories import EveCharacterFactory
from app_utils.testing import NoSocketsTestCase

from standingsrequests.models import (
    RequestLogEntry,
    StandingRequest,
    StandingRevocation,
)
from standingsrequests.tests.factories import (
    ContactCharacterFactory,
    ContactSetFactory,
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StandingRevocationCorporationFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
)
from standingsrequests.tests.utils import TestCaseWithClearCache
from standingsrequests.views import manage_requests

MODULE_PATH = "standingsrequests.views.manage_requests"


class TestEffectiveRequestsData2(TestCaseWithClearCache):
    @patch(MODULE_PATH + ".compose_standing_requests_data")
    def test_manage_requests_list(self, mock_compose_standing_requests_data):
        # given
        contact_id = 90_000_001
        contact_name = "Bruce Wayne"
        request_date = now()
        obj_1 = {
            "contact_id": contact_id,
            "contact_name": contact_name,
            "contact_icon_url": "",
            "contact_name_html": {
                "display": "",
                "sort": "",
            },
            "corporation_id": 98_000_000,
            "corporation_name": "Wayne Technologies",
            "corporation_ticker": "WYT",
            "alliance_id": 99_000_001,
            "alliance_name": "Wayne Enterprises",
            "request_date": request_date,
            "action_date": now(),
            "has_scopes": True,
            "state": "Member",
            "reason": "",
            "labels": [],
            "main_character_name": "Bruce Wayne",
            "main_character_ticker": "WYT",
            "main_character_icon_url": "url",
            "main_character_html": "Bruce Wayne",
            "actioned": "",
            "is_effective": True,
            "is_corporation": False,
            "is_character": True,
            "action_by": "",
        }
        mock_compose_standing_requests_data.return_value = [obj_1]
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.get(reverse("standingsrequests:manage_requests_list"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(len(response.context["requests"]), 1)
        obj_2 = response.context["requests"].pop()
        self.assertDictEqual(obj_1, obj_2)

    @patch(MODULE_PATH + ".compose_standing_requests_data")
    def test_manage_revocations_list(self, mock_compose_standing_requests_data):
        # given
        contact_id = 90_000_001
        contact_name = "Bruce Wayne"
        request_date = now()
        obj_1 = {
            "contact_id": contact_id,
            "contact_name": contact_name,
            "contact_icon_url": "",
            "contact_name_html": {
                "display": "",
                "sort": "",
            },
            "corporation_id": 98_000_000,
            "corporation_name": "Wayne Technologies",
            "corporation_ticker": "WYT",
            "alliance_id": 99_000_001,
            "alliance_name": "Wayne Enterprises",
            "request_date": request_date,
            "action_date": now(),
            "has_scopes": True,
            "state": "Member",
            "reason": "",
            "labels": [],
            "main_character_name": "Bruce Wayne",
            "main_character_ticker": "WYT",
            "main_character_icon_url": "url",
            "main_character_html": "Bruce Wayne",
            "actioned": "",
            "is_effective": True,
            "is_corporation": False,
            "is_character": True,
            "action_by": "",
        }
        mock_compose_standing_requests_data.return_value = [obj_1]
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.get(reverse("standingsrequests:manage_revocations_list"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(len(response.context["revocations"]), 1)
        obj_2 = response.context["revocations"].pop()
        self.assertDictEqual(obj_1, obj_2)


@patch(MODULE_PATH + ".notify")
@patch(MODULE_PATH + ".RequestLogEntry.objects.create_from_standing_request")
class TestManageRequestsWrite(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()

    def test_should_mark_as_actioned_when_sr_found(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRequestCharacterFactory()
        user = UserMainApproverFactory()
        request = self.factory.put(
            reverse(
                "standingsrequests:manage_requests_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )
        request.user = user

        # when
        response = manage_requests.manage_requests_write(request, sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, user)
        self.assertTrue(sr.action_date)
        self.assertTrue(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_return_not_found_when_sr_not_found(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        user = UserMainApproverFactory()
        contact_id = 666
        request = self.factory.put(
            reverse(
                "standingsrequests:manage_requests_write",
                kwargs={"contact_id": contact_id},
            )
        )
        request.user = user

        # when
        response = manage_requests.manage_requests_write(request, contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertFalse(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_delete_sr_when_found_and_not_notify_requestor(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRequestCharacterFactory()

        user = UserMainApproverFactory()
        request = self.factory.delete(
            reverse(
                "standingsrequests:manage_requests_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )
        request.user = user

        # when
        with patch(MODULE_PATH + ".SR_NOTIFICATIONS_ENABLED", False):
            response = manage_requests.manage_requests_write(request, sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(
            StandingRequest.objects.filter(contact_id=sr.contact_id).exists()
        )
        self.assertTrue(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_delete_sr_when_found_and_notify_requestor(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRequestCharacterFactory()
        EveEntityCharacterFactory(id=sr.contact_id)
        user = UserMainApproverFactory()
        request = self.factory.delete(
            reverse(
                "standingsrequests:manage_requests_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )
        request.user = user

        # when
        with patch(MODULE_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            response = manage_requests.manage_requests_write(request, sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(
            StandingRequest.objects.filter(contact_id=sr.contact_id).exists()
        )
        self.assertTrue(mock_create_from_standing_request.called)
        self.assertTrue(mock_notify.called)

    def test_should_return_not_found_when_sr_for_delete_not_found(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        user = UserMainApproverFactory()
        contact_id = 666
        request = self.factory.delete(
            reverse(
                "standingsrequests:manage_requests_write",
                kwargs={"contact_id": contact_id},
            )
        )
        request.user = user

        # when
        with self.assertRaises(Http404):
            manage_requests.manage_requests_write(request, contact_id)

        # then
        self.assertFalse(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)


@patch(MODULE_PATH + ".notify")
@patch(MODULE_PATH + ".RequestLogEntry.objects.create_from_standing_request")
class TestManageRevocationsWrite(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()

    def test_should_mark_as_actioned_when_sr_found(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory()
        user = UserMainApproverFactory()
        request = self.factory.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )
        request.user = user

        # when
        response = manage_requests.manage_revocations_write(request, sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, user)
        self.assertTrue(sr.action_date)
        self.assertTrue(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_return_not_found_when_sr_not_found(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        user = UserMainApproverFactory()
        contact_id = 666
        request = self.factory.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": contact_id},
            )
        )
        request.user = user

        # when
        response = manage_requests.manage_revocations_write(request, contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertFalse(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_return_404_response_when_confirming_missing_revocation(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": 666},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertFalse(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_return_404_response_when_revocation_already_confirmed(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory(
            action_by=UserMainApproverFactory(), action_date=now()
        )
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        action_by, action_date = sr.action_by, sr.action_date
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, action_by)
        self.assertEqual(sr.action_date, action_date)
        self.assertFalse(sr.is_effective)
        self.assertFalse(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_return_404_response_when_revocation_is_effective(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory(effective=True)
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        action_by, action_date = sr.action_by, sr.action_date
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, action_by)
        self.assertEqual(sr.action_date, action_date)
        self.assertTrue(sr.is_effective)
        self.assertFalse(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_delete_sr_when_found_and_not_notify_requestor(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory()

        user = UserMainApproverFactory()
        request = self.factory.delete(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )
        request.user = user

        # when
        with patch(MODULE_PATH + ".SR_NOTIFICATIONS_ENABLED", False):
            response = manage_requests.manage_revocations_write(request, sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(
            StandingRevocation.objects.filter(contact_id=sr.contact_id).exists()
        )
        self.assertTrue(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)

    def test_should_delete_sr_when_found_and_notify_requestor(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory()
        EveEntityCharacterFactory(id=sr.contact_id)
        user = UserMainApproverFactory()
        request = self.factory.delete(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )
        request.user = user

        # when
        with patch(MODULE_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            response = manage_requests.manage_revocations_write(request, sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(
            StandingRequest.objects.filter(contact_id=sr.contact_id).exists()
        )
        self.assertTrue(mock_create_from_standing_request.called)
        self.assertTrue(mock_notify.called)

    def test_should_return_not_found_when_sr_for_delete_not_found(
        self, mock_create_from_standing_request: MagicMock, mock_notify: MagicMock
    ):
        # given
        user = UserMainApproverFactory()
        contact_id = 666
        request = self.factory.delete(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": contact_id},
            )
        )
        request.user = user

        # when
        with self.assertRaises(Http404):
            manage_requests.manage_revocations_write(request, contact_id)

        # then
        self.assertFalse(mock_create_from_standing_request.called)
        self.assertFalse(mock_notify.called)


@patch("standingsrequests.managers.create_eve_entities")
@patch(MODULE_PATH + ".SR_NOTIFICATIONS_ENABLED", True)
@patch(MODULE_PATH + ".notify")
class TestManageRevocationsWriteWithoutUser(NoSocketsTestCase):
    def test_should_confirm_revocation(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory(user=None)
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertTrue(revocation.action_date)
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, RequestLogEntry.Action.CONFIRMED)
        self.assertEqual(entry.requested_by.user.username, "deleted")
        self.assertFalse(mock_notify.called)

    def test_should_reject_revocation(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory(user=None)
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.delete(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRevocation.objects.exists())
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, RequestLogEntry.Action.REJECTED)
        self.assertEqual(entry.requested_by.user.username, "deleted")
        self.assertFalse(mock_notify.called)

    def test_should_confirm_revocation_after_account_was_deleted(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)
        user.delete()
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertTrue(revocation.action_date)
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, RequestLogEntry.Action.CONFIRMED)
        self.assertEqual(entry.requested_by.user.username, "deleted")
        self.assertFalse(mock_notify.called)

    def test_should_reject_revocation_after_account_was_deleted(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)
        user.delete()
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.delete(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRevocation.objects.exists())
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, RequestLogEntry.Action.REJECTED)
        self.assertEqual(entry.requested_by.user.username, "deleted")
        self.assertFalse(mock_notify.called)

    def test_should_confirm_corporation_revocation(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        sr = StandingRevocationCorporationFactory(user=None)
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        sr.refresh_from_db()
        self.assertTrue(sr.action_date)
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, RequestLogEntry.Action.CONFIRMED)
        self.assertEqual(entry.requested_by.user.username, "deleted")
        self.assertFalse(mock_notify.called)

    def test_should_reject_corporation_revocation(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        sr = StandingRevocationCorporationFactory(user=None)
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.delete(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRevocation.objects.exists())
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, RequestLogEntry.Action.REJECTED)
        self.assertEqual(entry.requested_by.user.username, "deleted")
        self.assertFalse(mock_notify.called)

    def test_should_confirm_all_revocations_when_only_one_has_a_user(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        sr = StandingRevocationCharacterFactory(user=None)
        user = UserMainRequestorFactory()
        StandingRevocationCharacterFactory(contact_id=sr.contact_id, user=user)
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                kwargs={"contact_id": sr.contact_id},
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRevocation.objects.pending_requests().exists())
        self.assertCountEqual(
            RequestLogEntry.objects.values_list(
                "requested_by__user__username", flat=True
            ),
            ["deleted", user.username],
        )
        self.assertFalse(mock_notify.called)

    def test_should_list_revocation_after_account_was_deleted(
        self, mock_notify: MagicMock, mock_create_eve_entities: MagicMock
    ):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )
        user.delete()
        self.client.force_login(UserMainApproverFactory())

        # when
        response = self.client.get(reverse("standingsrequests:manage_revocations_list"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            [obj["contact_id"] for obj in response.context["revocations"]],
            [character.character_id],
        )


@patch("standingsrequests.managers.create_eve_entities", MagicMock())
@patch(MODULE_PATH + ".SR_NOTIFICATIONS_ENABLED", True)
@patch(MODULE_PATH + ".notify")
class TestManageWriteChangesPendingOnly(NoSocketsTestCase):
    def setUp(self):
        self.approver = UserMainApproverFactory()
        self.client.force_login(self.approver)

    def _confirm(self, view_name: str, contact_id: int):
        return self.client.put(
            reverse(f"standingsrequests:{view_name}", args=[contact_id])
        )

    def _reject(self, view_name: str, contact_id: int):
        return self.client.delete(
            reverse(f"standingsrequests:{view_name}", args=[contact_id])
        )

    def _assert_not_found_and_unchanged(self, response, sr, mock_notify: MagicMock):
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        current = type(sr).objects.get(pk=sr.pk)
        self.assertEqual(model_to_dict(current), model_to_dict(sr))
        other_model = StandingRevocation if sr.is_standing_request else StandingRequest
        self.assertFalse(other_model.objects.exists())
        self.assertFalse(RequestLogEntry.objects.exists())
        self.assertFalse(mock_notify.called)

    def _assert_logged_once(self, action: RequestLogEntry.Action):
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, action)
        self.assertEqual(entry.action_by.user, self.approver)

    def test_should_not_confirm_confirmed_request(self, mock_notify: MagicMock):
        # given
        sr = StandingRequestCharacterFactory(
            action_by=UserMainApproverFactory(), action_date=now()
        )

        # when
        response = self._confirm("manage_requests_write", sr.contact_id)

        # then
        self._assert_not_found_and_unchanged(response, sr, mock_notify)

    def test_should_not_reject_confirmed_request(self, mock_notify: MagicMock):
        # given
        sr = StandingRequestCharacterFactory(
            action_by=UserMainApproverFactory(), action_date=now()
        )
        EveEntityCharacterFactory(id=sr.contact_id)

        # when
        response = self._reject("manage_requests_write", sr.contact_id)

        # then
        self._assert_not_found_and_unchanged(response, sr, mock_notify)

    def test_should_not_confirm_effective_request(self, mock_notify: MagicMock):
        # given
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        response = self._confirm("manage_requests_write", sr.contact_id)

        # then
        self._assert_not_found_and_unchanged(response, sr, mock_notify)

    def test_should_not_reject_effective_request(self, mock_notify: MagicMock):
        # given
        sr = StandingRequestCharacterFactory(effective=True)
        EveEntityCharacterFactory(id=sr.contact_id)

        # when
        response = self._reject("manage_requests_write", sr.contact_id)

        # then
        self._assert_not_found_and_unchanged(response, sr, mock_notify)

    def test_should_not_reject_confirmed_revocation(self, mock_notify: MagicMock):
        # given
        sr = StandingRevocationCharacterFactory(
            action_by=UserMainApproverFactory(), action_date=now()
        )
        EveEntityCharacterFactory(id=sr.contact_id)

        # when
        response = self._reject("manage_revocations_write", sr.contact_id)

        # then
        self._assert_not_found_and_unchanged(response, sr, mock_notify)

    def test_should_not_reject_effective_revocation(self, mock_notify: MagicMock):
        # given
        sr = StandingRevocationCharacterFactory(effective=True)
        EveEntityCharacterFactory(id=sr.contact_id)

        # when
        response = self._reject("manage_revocations_write", sr.contact_id)

        # then
        self._assert_not_found_and_unchanged(response, sr, mock_notify)

    def test_should_return_404_when_confirming_missing_request(
        self, mock_notify: MagicMock
    ):
        # when
        response = self._confirm("manage_requests_write", 666)

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertFalse(RequestLogEntry.objects.exists())
        self.assertFalse(mock_notify.called)

    def test_should_return_404_when_rejecting_missing_request(
        self, mock_notify: MagicMock
    ):
        # when
        response = self._reject("manage_requests_write", 666)

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertFalse(RequestLogEntry.objects.exists())
        self.assertFalse(mock_notify.called)

    def test_should_return_404_when_rejecting_missing_revocation(
        self, mock_notify: MagicMock
    ):
        # when
        response = self._reject("manage_revocations_write", 666)

        # then
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertFalse(RequestLogEntry.objects.exists())
        self.assertFalse(mock_notify.called)

    def test_should_confirm_request_after_timeout(self, mock_notify: MagicMock):
        # given
        sr = StandingRequestCharacterFactory(
            action_by=UserMainApproverFactory(),
            action_date=now() - dt.timedelta(days=7),
        )
        ContactSetFactory(date=now())
        sr.check_actioned_timeout()  # resets the request

        # when
        response = self._confirm("manage_requests_write", sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, self.approver)
        self.assertTrue(sr.action_date)
        self._assert_logged_once(RequestLogEntry.Action.CONFIRMED)

    def test_should_reject_request_after_timeout(self, mock_notify: MagicMock):
        # given
        sr = StandingRequestCharacterFactory(
            action_by=UserMainApproverFactory(),
            action_date=now() - dt.timedelta(days=7),
        )
        ContactSetFactory(date=now())
        sr.check_actioned_timeout()  # resets the request
        EveEntityCharacterFactory(id=sr.contact_id)

        # when
        response = self._reject("manage_requests_write", sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())
        self._assert_logged_once(RequestLogEntry.Action.REJECTED)
        self.assertEqual(mock_notify.call_args.kwargs["user"], sr.user)

    def test_should_create_revocation_when_rejecting_request_with_standing_in_game(
        self, mock_notify: MagicMock
    ):
        # given
        sr = StandingRequestCharacterFactory()
        ContactCharacterFactory(contact_id=sr.contact_id, standing=5)

        # when
        response = self._reject("manage_requests_write", sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertEqual(revocation.user, sr.user)
        self.assertTrue(revocation.is_pending)
        self._assert_logged_once(RequestLogEntry.Action.REJECTED)
        self.assertEqual(mock_notify.call_count, 1)

    def test_should_confirm_revocation_after_timeout(self, mock_notify: MagicMock):
        # given
        sr = StandingRevocationCharacterFactory(
            action_by=UserMainApproverFactory(),
            action_date=now() - dt.timedelta(days=7),
        )
        ContactSetFactory(date=now())
        sr.check_actioned_timeout()  # resets the revocation

        # when
        response = self._confirm("manage_revocations_write", sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, self.approver)
        self.assertTrue(sr.action_date)
        self._assert_logged_once(RequestLogEntry.Action.CONFIRMED)

    def test_should_reject_revocation_after_timeout(self, mock_notify: MagicMock):
        # given
        sr = StandingRevocationCharacterFactory(
            action_by=UserMainApproverFactory(),
            action_date=now() - dt.timedelta(days=7),
        )
        ContactSetFactory(date=now())
        sr.check_actioned_timeout()  # resets the revocation
        EveEntityCharacterFactory(id=sr.contact_id)

        # when
        response = self._reject("manage_revocations_write", sr.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())
        self._assert_logged_once(RequestLogEntry.Action.REJECTED)
        self.assertEqual(mock_notify.call_args.kwargs["user"], sr.user)

    def test_should_confirm_pending_revocation_only(self, mock_notify: MagicMock):
        # given
        confirmed = StandingRevocationCharacterFactory(
            action_by=UserMainApproverFactory(), action_date=now()
        )
        pending = StandingRevocationCharacterFactory(contact_id=confirmed.contact_id)

        # when
        response = self._confirm("manage_revocations_write", pending.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        current = StandingRevocation.objects.get(pk=confirmed.pk)
        self.assertEqual(model_to_dict(current), model_to_dict(confirmed))
        pending.refresh_from_db()
        self.assertEqual(pending.action_by, self.approver)
        self._assert_logged_once(RequestLogEntry.Action.CONFIRMED)

    def test_should_reject_pending_revocation_only(self, mock_notify: MagicMock):
        # given
        confirmed = StandingRevocationCharacterFactory(
            action_by=UserMainApproverFactory(), action_date=now()
        )
        pending = StandingRevocationCharacterFactory(contact_id=confirmed.contact_id)
        EveEntityCharacterFactory(id=pending.contact_id)

        # when
        response = self._reject("manage_revocations_write", pending.contact_id)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        current = StandingRevocation.objects.get(pk=confirmed.pk)
        self.assertEqual(model_to_dict(current), model_to_dict(confirmed))
        self.assertFalse(StandingRevocation.objects.filter(pk=pending.pk).exists())
        self._assert_logged_once(RequestLogEntry.Action.REJECTED)
        self.assertEqual(mock_notify.call_args.kwargs["user"], pending.user)


@patch(MODULE_PATH + ".app_config.standings_source_entity")
class TestManageStandings(NoSocketsTestCase):
    def test_can_open_page(self, mock_standings_source_entity: MagicMock):
        # given
        organization = EveEntityAllianceFactory()
        mock_standings_source_entity.return_value = organization
        StandingRequestCharacterFactory()
        StandingRequestCharacterFactory()
        StandingRevocationCharacterFactory()
        user = UserMainApproverFactory()
        self.client.force_login(user)

        # when
        response = self.client.get(reverse("standingsrequests:manage"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response.context["requests_count"], 2)
        self.assertEqual(response.context["revocations_count"], 1)
        self.assertEqual(response.context["organization"], organization)


class TestManageListsWhenEsiIsDown(TestCaseWithClearCache):
    def setUp(self):
        cache.clear()
        self.client.force_login(UserMainApproverFactory())

    def test_should_list_corporation_requests_when_error_limit_is_reached(self):
        # given
        sr = StandingRequestCorporationFactory()

        # when
        with patch(
            "esi.openapi_clients.EsiOperation.result",
            side_effect=ESIErrorLimitException(reset=10),
        ):
            response = self.client.get(
                reverse("standingsrequests:manage_requests_list")
            )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            [obj["contact_id"] for obj in response.context["requests"]],
            [sr.contact_id],
        )

    def test_should_list_corporation_requests_when_esi_returns_server_error(self):
        # given
        sr = StandingRequestCorporationFactory()

        # when
        with patch(
            "esi.openapi_clients.EsiOperation.result",
            side_effect=HTTPServerError(503, {}, None),
        ):
            response = self.client.get(
                reverse("standingsrequests:manage_requests_list")
            )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            [obj["contact_id"] for obj in response.context["requests"]],
            [sr.contact_id],
        )

    def test_should_list_corporation_revocations_when_error_limit_is_reached(self):
        # given
        sr = StandingRevocationCorporationFactory()

        # when
        with patch(
            "esi.openapi_clients.EsiOperation.result",
            side_effect=ESIErrorLimitException(reset=10),
        ):
            response = self.client.get(
                reverse("standingsrequests:manage_revocations_list")
            )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            [obj["contact_id"] for obj in response.context["revocations"]],
            [sr.contact_id],
        )

    def test_should_list_corporation_revocations_when_esi_returns_server_error(self):
        # given
        sr = StandingRevocationCorporationFactory()

        # when
        with patch(
            "esi.openapi_clients.EsiOperation.result",
            side_effect=HTTPServerError(503, {}, None),
        ):
            response = self.client.get(
                reverse("standingsrequests:manage_revocations_list")
            )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            [obj["contact_id"] for obj in response.context["revocations"]],
            [sr.contact_id],
        )
