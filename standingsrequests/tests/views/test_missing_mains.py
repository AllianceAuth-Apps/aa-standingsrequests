"""Tests for how lists show users with and without a main character."""

from unittest.mock import patch

from django.core.cache import cache
from django.urls import reverse
from esi.exceptions import HTTPServerError

from app_utils.testdata_factories import UserFactory

from standingsrequests.tests.factories import (
    ContactCorporationFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCorporationFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
)
from standingsrequests.tests.utils import TestCaseWithClearCache

PLACEHOLDER_HTML = (
    '<span class="text-nowrap">'
    '<img src="https://images.evetech.net/characters/1/portrait?size=32" '
    'class="rounded-circle" style="width:32px;min-width:32px;height:32px"> -</span>'
)


def _main_html(user) -> str:
    """Return the expected label for the main character of a user."""
    main = user.profile.main_character
    return (
        f'<span class="text-nowrap" '
        f'title="{main.corporation_name}, {main.alliance_name}">'
        f'<img src="{main.portrait_url(32)}" class="rounded-circle" '
        f'style="width:32px;min-width:32px;height:32px"> '
        f"[{main.corporation_ticker}] {main.character_name}</span>"
    )


class MainsTestCase(TestCaseWithClearCache):
    """Base class for tests with an approver and without ESI."""

    def setUp(self):
        cache.clear()
        # class decorators would not apply to the tests of subclasses
        patcher = patch(
            "esi.openapi_clients.EsiOperation.result",
            side_effect=HTTPServerError(503, {}, None),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(UserMainApproverFactory())

    def _fetch_json(self, view_name: str) -> dict:
        response = self.client.get(reverse(f"standingsrequests:{view_name}"))
        return response.json()["data"][0]


class TestCorporationStandings(MainsTestCase):
    def _fetch(self) -> dict:
        return self._fetch_json("corporation_standings_data")

    def test_should_show_placeholder_when_user_has_no_main(self):
        # given
        contact = ContactCorporationFactory()
        user = UserFactory()
        StandingRequestCorporationFactory(contact_id=contact.eve_entity_id, user=user)

        # when
        obj = self._fetch()

        # then
        self.assertEqual(obj["main_character_name"], "-")
        self.assertHTMLEqual(obj["main_character_html"]["display"], PLACEHOLDER_HTML)
        self.assertEqual(obj["main_character_html"]["sort"], "-")
        self.assertEqual(obj["state"], user.profile.state.name)

    def test_should_show_main_when_user_has_one(self):
        # given
        contact = ContactCorporationFactory()
        user = UserMainRequestorFactory()
        StandingRequestCorporationFactory(contact_id=contact.eve_entity_id, user=user)

        # when
        obj = self._fetch()

        # then
        main_name = user.profile.main_character.character_name
        self.assertEqual(obj["main_character_name"], main_name)
        self.assertHTMLEqual(obj["main_character_html"]["display"], _main_html(user))
        self.assertEqual(obj["main_character_html"]["sort"], main_name)
        self.assertEqual(obj["state"], user.profile.state.name)

    def test_should_show_dash_when_corporation_has_no_request(self):
        # given
        ContactCorporationFactory()

        # when
        obj = self._fetch()

        # then
        self.assertEqual(obj["main_character_name"], "-")
        self.assertEqual(obj["main_character_html"]["display"], "-")
        self.assertEqual(obj["state"], "-")


class TestEffectiveRequests(MainsTestCase):
    def _fetch(self) -> dict:
        return self._fetch_json("effective_requests_data")

    def test_should_show_placeholder_when_user_has_no_main(self):
        # given
        StandingRequestCorporationFactory(user=UserFactory(), effective=True)

        # when
        obj = self._fetch()

        # then
        self.assertEqual(obj["main_character_name"], "-")
        self.assertHTMLEqual(obj["main_character_html"], PLACEHOLDER_HTML)

    def test_should_show_main_when_user_has_one(self):
        # given
        user = UserMainRequestorFactory()
        StandingRequestCorporationFactory(user=user, effective=True)

        # when
        obj = self._fetch()

        # then
        self.assertHTMLEqual(obj["main_character_html"], _main_html(user))


class TestManageRequests(MainsTestCase):
    def _assert_list_shows(self, view_name: str, expected_html: str):
        # when
        response = self.client.get(reverse(f"standingsrequests:{view_name}"))

        # then
        self.assertContains(response, f"<td>{expected_html}</td>", html=True)

    def test_should_show_placeholder_when_user_of_request_has_no_main(self):
        # given
        StandingRequestCorporationFactory(user=UserFactory())

        # when/then
        self._assert_list_shows("manage_requests_list", PLACEHOLDER_HTML)

    def test_should_show_main_when_user_of_request_has_one(self):
        # given
        user = UserMainRequestorFactory()
        StandingRequestCorporationFactory(user=user)

        # when/then
        self._assert_list_shows("manage_requests_list", _main_html(user))

    def test_should_show_placeholder_when_user_of_revocation_has_no_main(self):
        # given
        StandingRevocationCorporationFactory(user=UserFactory())

        # when/then
        self._assert_list_shows("manage_revocations_list", PLACEHOLDER_HTML)

    def test_should_show_placeholder_when_revocation_has_no_user(self):
        # given
        StandingRevocationCorporationFactory(user=None)

        # when/then
        self._assert_list_shows("manage_revocations_list", PLACEHOLDER_HTML)

    def test_should_show_main_when_user_of_revocation_has_one(self):
        # given
        user = UserMainRequestorFactory()
        StandingRevocationCorporationFactory(user=user)

        # when/then
        self._assert_list_shows("manage_revocations_list", _main_html(user))
