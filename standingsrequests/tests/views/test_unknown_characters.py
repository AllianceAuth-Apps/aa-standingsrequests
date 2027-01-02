"""Tests for lists with characters unknown to Auth or corporations not in ESI."""

from http import HTTPStatus
from unittest.mock import patch

from django.core.cache import cache
from django.urls import reverse
from esi.exceptions import HTTPServerError
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityCharacterFactory,
    EveEntityCorporationFactory,
)

from allianceauth.eveonline.models import EveCharacter
from app_utils.testdata_factories import EveCharacterFactory
from app_utils.testing import (
    add_character_to_user,
    json_response_to_python,
    response_text,
)

from standingsrequests.models import (
    RequestLogEntry,
    StandingRequest,
    StandingRevocation,
)
from standingsrequests.tests.factories import (
    CharacterAffiliationFactory,
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StandingRevocationCorporationFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
)
from standingsrequests.tests.utils import TestCaseWithClearCache
from standingsrequests.views._common import compose_standing_requests_data

HAS_SCOPES = "Has required scopes"
MISSING_SCOPES = "Does not have required scopes"
UNCHECKED_SCOPES = "Scopes could not be checked"
SCOPE = "abc"
CORPORATION_ID = 98_700_001
UNKNOWN_ID = 90_700_001
UNKNOWN_NAME = "Bruce Wayne"


class UnknownCharacterTestCase(TestCaseWithClearCache):
    """Base class for tests with an approver and without ESI."""

    def setUp(self):
        cache.clear()
        # class decorators would not apply to the tests of subclasses
        for patcher in (
            patch("standingsrequests.managers.create_eve_entities"),
            patch("standingsrequests.views.manage_requests.notify"),
            patch(
                "standingsrequests.core.scopes.app_config.required_scopes_for_state",
                return_value=[SCOPE],
            ),
            patch(
                "esi.openapi_clients.EsiOperation.result",
                side_effect=HTTPServerError(503, {}, None),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.approver = UserMainApproverFactory()
        self.client.force_login(self.approver)

    def _create_affiliation(self, **kwargs):
        return CharacterAffiliationFactory(
            character=EveEntityCharacterFactory(id=UNKNOWN_ID, name=UNKNOWN_NAME),
            **kwargs,
        )


class TestListsWithUnknownCharacter(UnknownCharacterTestCase):
    def _assert_manage_list_shows_unknown_character(self, view_name: str):
        # when
        response = self.client.get(reverse(f"standingsrequests:{view_name}"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        content = response_text(response)
        self.assertIn(UNKNOWN_NAME, content)
        self.assertIn(MISSING_SCOPES, content)
        self.assertNotIn(HAS_SCOPES, content)

    def test_should_list_request(self):
        # given
        self._create_affiliation()
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID)

        # when/then
        self._assert_manage_list_shows_unknown_character("manage_requests_list")

    def test_should_list_revocation(self):
        # given
        self._create_affiliation()
        StandingRevocationCharacterFactory(contact_id=UNKNOWN_ID)

        # when/then
        self._assert_manage_list_shows_unknown_character("manage_revocations_list")

    def test_should_list_revocation_without_user(self):
        # given
        self._create_affiliation()
        StandingRevocationCharacterFactory(contact_id=UNKNOWN_ID, user=None)

        # when/then
        self._assert_manage_list_shows_unknown_character("manage_revocations_list")

    def test_should_list_effective_request(self):
        # given
        self._create_affiliation()
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID, effective=True)

        # when
        response = self.client.get(reverse("standingsrequests:effective_requests_data"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        obj = json_response_to_python(response)["data"][0]
        self.assertEqual(obj["contact_name"], UNKNOWN_NAME)
        self.assertFalse(obj["has_scopes"])
        self.assertIn(MISSING_SCOPES, obj["scopes_state_html"])

    def test_should_list_character_without_affiliation(self):
        # given
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID)
        StandingRevocationCharacterFactory(contact_id=UNKNOWN_ID)
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID + 1, effective=True)

        for view_name in (
            "manage_requests_list",
            "manage_revocations_list",
            "effective_requests_data",
        ):
            with self.subTest(view_name=view_name):
                # when
                response = self.client.get(reverse(f"standingsrequests:{view_name}"))

                # then
                self.assertEqual(response.status_code, HTTPStatus.OK)
                self.assertIn(MISSING_SCOPES, response.content.decode())

    def test_should_list_request_after_character_was_deleted_from_auth(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(user, character, scopes=[SCOPE])
        sr = StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id
        )
        EveCharacter.objects.get(pk=character.pk).delete()

        # when
        response = self.client.get(reverse("standingsrequests:manage_requests_list"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        obj = response.context["requests"][0]
        self.assertEqual(obj["contact_id"], sr.contact_id)
        self.assertFalse(obj["has_scopes"])

    def test_should_not_affect_other_entries(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(user, character, scopes=[SCOPE])
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID, user=user)
        StandingRequestCharacterFactory(contact_id=character.character_id, user=user)
        corporation_request = StandingRequestCorporationFactory(user=user)

        # when
        response = self.client.get(reverse("standingsrequests:manage_requests_list"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            {
                obj["contact_id"]: obj["has_scopes"]
                for obj in response.context["requests"]
            },
            {
                UNKNOWN_ID: False,
                character.character_id: True,
                corporation_request.contact_id: None,
            },
        )


class TestListsWithCorporationWhenEsiIsDown(UnknownCharacterTestCase):
    def _assert_lists_show_corporation(self, name: str):
        for view_name, factory, params in (
            ("manage_requests_list", StandingRequestCorporationFactory, {}),
            ("manage_revocations_list", StandingRevocationCorporationFactory, {}),
            (
                "effective_requests_data",
                StandingRequestCorporationFactory,
                {"effective": True},
            ),
        ):
            with self.subTest(view_name=view_name):
                # given
                StandingRequest.objects.all().delete()
                factory(contact_id=CORPORATION_ID, **params)

                # when
                response = self.client.get(reverse(f"standingsrequests:{view_name}"))

                # then
                self.assertEqual(response.status_code, HTTPStatus.OK)
                content = response.content.decode()
                self.assertIn(name, content)
                self.assertIn(UNCHECKED_SCOPES, content)
                self.assertNotIn(MISSING_SCOPES, content)
                self.assertNotIn(HAS_SCOPES, content)

    def test_should_show_stored_name(self):
        # given
        EveEntityCorporationFactory(id=CORPORATION_ID, name="Wayne Technologies")

        # when/then
        self._assert_lists_show_corporation("Wayne Technologies")

    def test_should_show_id_when_name_is_not_stored(self):
        # when/then
        self._assert_lists_show_corporation(f"#{CORPORATION_ID}")


class TestComposeDataForUnknownCharacter(UnknownCharacterTestCase):
    def _compose(self, quick_check=False) -> dict:
        return compose_standing_requests_data(
            StandingRequest.objects.all(), quick_check=quick_check
        )[0]

    def test_should_use_affiliation_with_alliance(self):
        # given
        affiliation = self._create_affiliation()
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID)

        for quick_check in (False, True):
            with self.subTest(quick_check=quick_check):
                # when
                obj = self._compose(quick_check)

                # then
                self.assertEqual(obj["contact_name"], UNKNOWN_NAME)
                self.assertEqual(obj["corporation_id"], affiliation.corporation.id)
                self.assertEqual(obj["corporation_name"], affiliation.corporation.name)
                self.assertEqual(obj["alliance_id"], affiliation.alliance.id)
                self.assertEqual(obj["alliance_name"], affiliation.alliance.name)
                self.assertIs(obj["has_scopes"], False)

    def test_should_use_affiliation_without_alliance(self):
        # given
        affiliation = self._create_affiliation(alliance=None)
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID)

        # when
        obj = self._compose()

        # then
        self.assertEqual(obj["contact_name"], UNKNOWN_NAME)
        self.assertEqual(obj["corporation_name"], affiliation.corporation.name)
        self.assertIsNone(obj["alliance_id"])
        self.assertEqual(obj["alliance_name"], "")
        self.assertIs(obj["has_scopes"], False)

    def test_should_report_missing_scopes_when_state_requires_none(self):
        # given
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID)

        # when
        with patch(
            "standingsrequests.core.scopes.app_config.required_scopes_for_state",
            return_value=[],
        ):
            obj = self._compose()

        # then
        self.assertIs(obj["has_scopes"], False)


class TestComposeDataForKnownCharacter(UnknownCharacterTestCase):
    def _compose_has_scopes(self, owner, requestor, scopes) -> bool:
        # given
        character = EveCharacterFactory()
        if owner:
            add_character_to_user(owner, character, scopes=scopes)
        StandingRequestCharacterFactory(
            contact_id=character.character_id, user=requestor
        )

        # when
        return compose_standing_requests_data(StandingRequest.objects.all())[0][
            "has_scopes"
        ]

    def test_should_report_scopes_when_user_has_them(self):
        user = UserMainRequestorFactory()
        self.assertIs(self._compose_has_scopes(user, user, [SCOPE]), True)

    def test_should_report_missing_scopes_when_user_has_other_scopes(self):
        user = UserMainRequestorFactory()
        self.assertIs(self._compose_has_scopes(user, user, ["other"]), False)

    def test_should_report_missing_scopes_when_other_user_is_owner(self):
        owner = UserMainRequestorFactory()
        requestor = UserMainRequestorFactory()
        self.assertIs(self._compose_has_scopes(owner, requestor, [SCOPE]), False)

    def test_should_report_missing_scopes_when_character_has_no_owner(self):
        requestor = UserMainRequestorFactory()
        self.assertIs(self._compose_has_scopes(None, requestor, [SCOPE]), False)


class TestManageUnknownCharacter(UnknownCharacterTestCase):
    def setUp(self):
        super().setUp()
        self._create_affiliation()

    def _url(self, view_name: str) -> str:
        return reverse(f"standingsrequests:{view_name}", args=[UNKNOWN_ID])

    def _assert_logged(self, action: RequestLogEntry.Action):
        entry = RequestLogEntry.objects.get()
        self.assertEqual(entry.action, action)
        self.assertEqual(entry.requested_for.character_id, UNKNOWN_ID)

    def test_should_confirm_request(self):
        # given
        sr = StandingRequestCharacterFactory(contact_id=UNKNOWN_ID)

        # when
        response = self.client.put(self._url("manage_requests_write"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, self.approver)
        self._assert_logged(RequestLogEntry.Action.CONFIRMED)

    def test_should_reject_request(self):
        # given
        StandingRequestCharacterFactory(contact_id=UNKNOWN_ID)

        # when
        response = self.client.delete(self._url("manage_requests_write"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRequest.objects.exists())
        self._assert_logged(RequestLogEntry.Action.REJECTED)

    def test_should_confirm_revocation(self):
        # given
        revocation = StandingRevocationCharacterFactory(contact_id=UNKNOWN_ID)

        # when
        response = self.client.put(self._url("manage_revocations_write"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        revocation.refresh_from_db()
        self.assertEqual(revocation.action_by, self.approver)
        self._assert_logged(RequestLogEntry.Action.CONFIRMED)

    def test_should_reject_revocation(self):
        # given
        StandingRevocationCharacterFactory(contact_id=UNKNOWN_ID)

        # when
        response = self.client.delete(self._url("manage_revocations_write"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRevocation.objects.exists())
        self._assert_logged(RequestLogEntry.Action.REJECTED)
