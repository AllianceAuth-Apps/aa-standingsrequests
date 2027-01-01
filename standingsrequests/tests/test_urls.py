import re
from http import HTTPStatus
from unittest.mock import MagicMock, patch

from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from esi.exceptions import HTTPServerError
from eveuniverse.tests.testdata.factories_2 import EveEntityAllianceFactory

from allianceauth.impersonate.utils import SESSION_KEY
from app_utils.testing import NoSocketsTestCase, response_text

from standingsrequests import urls
from standingsrequests.auth_hooks import StandingsRequestService
from standingsrequests.models import StandingRequest, StandingRevocation
from standingsrequests.tests.factories import (
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StandingRevocationCorporationFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
)
from standingsrequests.tests.utils import TestCaseWithClearCache

BASE_URL = "/standingsrequests/"


def _kwargs(pattern) -> dict:
    """Return dummy arguments for the URL pattern."""
    return dict.fromkeys(pattern.pattern.converters, 1)


class TestUrlRegistration(NoSocketsTestCase):
    def test_should_resolve_all_urls_below_the_app_path(self):
        for pattern in urls.urlpatterns:
            with self.subTest(name=pattern.name):
                # when
                url = reverse(
                    f"standingsrequests:{pattern.name}", kwargs=_kwargs(pattern)
                )

                # then
                self.assertTrue(url.startswith(BASE_URL))
                self.assertEqual(
                    resolve(url).view_name, f"standingsrequests:{pattern.name}"
                )

    def test_should_not_register_urls_at_the_site_root(self):
        for pattern in urls.urlpatterns:
            if pattern.name == "index":
                continue  # the site root belongs to Auth

            with self.subTest(name=pattern.name):
                url = reverse(
                    f"standingsrequests:{pattern.name}", kwargs=_kwargs(pattern)
                )

                # when/then
                with self.assertRaises(Resolver404):
                    resolve("/" + url.removeprefix(BASE_URL))

    def test_should_not_register_names_without_namespace(self):
        for pattern in urls.urlpatterns:
            with self.subTest(name=pattern.name), self.assertRaises(NoReverseMatch):
                # when/then
                reverse(pattern.name, kwargs=_kwargs(pattern))

    def test_should_not_register_urls_through_services_hook(self):
        # when
        service = StandingsRequestService()

        # then
        self.assertEqual(service.urlpatterns, [])


class ManagePageTestCase(TestCaseWithClearCache):
    """Base class for testing the manage page and its lists without ESI."""

    def setUp(self):
        # class decorators would not apply to the tests of subclasses
        for patcher in (
            patch("standingsrequests.managers.create_eve_entities"),
            patch(
                "esi.openapi_clients.EsiOperation.result",
                side_effect=HTTPServerError(503, {}, None),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _login(self, user, impersonated=False):
        self.client.force_login(user)
        if impersonated:
            session = self.client.session
            session[SESSION_KEY] = ["1"]
            session.save()

    def _open_manage_page(self):
        with patch(
            "standingsrequests.views.manage_requests.app_config.standings_source_entity",
            return_value=EveEntityAllianceFactory(),
        ):
            return self.client.get(reverse("standingsrequests:manage"))

    def _extract_urls(self, response, attribute: str) -> list[str]:
        """Return the URLs of an htmx attribute, e.g. hx-get."""
        return re.findall(rf'{attribute}="([^"]+)"', response_text(response))


def _create_character_item(factory_class):
    """Create a request or revocation for a character known to Auth."""
    user = UserMainRequestorFactory()
    return factory_class(user=user, contact_id=user.profile.main_character.character_id)


class TestManagePageLinks(ManagePageTestCase):
    def setUp(self):
        super().setUp()
        self._login(UserMainApproverFactory())

    def test_should_load_lists_from_app_urls(self):
        # when
        response = self._open_manage_page()

        # then
        self.assertEqual(
            self._extract_urls(response, "hx-get"),
            [
                "/standingsrequests/manage/requests/",
                "/standingsrequests/manage/revocations/",
            ],
        )

    def _assert_buttons_use_app_urls(self, list_name: str, expected_url: str):
        # when
        response = self.client.get(reverse(f"standingsrequests:{list_name}"))

        # then
        self.assertEqual(self._extract_urls(response, "hx-put"), [expected_url])
        self.assertEqual(self._extract_urls(response, "hx-delete"), [expected_url])

    def test_should_use_app_urls_for_character_requests(self):
        # given
        sr = _create_character_item(StandingRequestCharacterFactory)

        # when/then
        self._assert_buttons_use_app_urls(
            "manage_requests_list",
            f"/standingsrequests/manage/requests/{sr.contact_id}/",
        )

    def test_should_use_app_urls_for_corporation_requests(self):
        # given
        sr = StandingRequestCorporationFactory()

        # when/then
        self._assert_buttons_use_app_urls(
            "manage_requests_list",
            f"/standingsrequests/manage/requests/{sr.contact_id}/",
        )

    def test_should_use_app_urls_for_character_revocations(self):
        # given
        revocation = _create_character_item(StandingRevocationCharacterFactory)

        # when/then
        self._assert_buttons_use_app_urls(
            "manage_revocations_list",
            f"/standingsrequests/manage/revocations/{revocation.contact_id}/",
        )

    def test_should_use_app_urls_for_corporation_revocations(self):
        # given
        revocation = StandingRevocationCorporationFactory()

        # when/then
        self._assert_buttons_use_app_urls(
            "manage_revocations_list",
            f"/standingsrequests/manage/revocations/{revocation.contact_id}/",
        )


@patch("standingsrequests.views.manage_requests.notify", MagicMock())
@patch(
    "standingsrequests.views.manage_requests.EveEntity.objects.resolve_name",
    MagicMock(return_value="Bruce Wayne"),
)
class TestImpersonation(ManagePageTestCase):
    def setUp(self):
        super().setUp()
        self.user = UserMainApproverFactory()
        self._login(self.user, impersonated=True)

    def test_should_open_manage_page(self):
        # when
        response = self._open_manage_page()

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_should_list_requests(self):
        # given
        sr = StandingRequestCorporationFactory()

        # when
        response = self.client.get(reverse("standingsrequests:manage_requests_list"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            [obj["contact_id"] for obj in response.context["requests"]],
            [sr.contact_id],
        )

    def test_should_list_revocations(self):
        # given
        revocation = StandingRevocationCorporationFactory()

        # when
        response = self.client.get(reverse("standingsrequests:manage_revocations_list"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            [obj["contact_id"] for obj in response.context["revocations"]],
            [revocation.contact_id],
        )

    def test_should_confirm_request(self):
        # given
        sr = StandingRequestCharacterFactory()

        # when
        response = self.client.put(
            reverse("standingsrequests:manage_requests_write", args=[sr.contact_id])
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, self.user)

    def test_should_reject_request(self):
        # given
        sr = StandingRequestCharacterFactory()

        # when
        response = self.client.delete(
            reverse("standingsrequests:manage_requests_write", args=[sr.contact_id])
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_confirm_revocation(self):
        # given
        revocation = StandingRevocationCharacterFactory()

        # when
        response = self.client.put(
            reverse(
                "standingsrequests:manage_revocations_write",
                args=[revocation.contact_id],
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        revocation.refresh_from_db()
        self.assertEqual(revocation.action_by, self.user)

    def test_should_reject_revocation(self):
        # given
        revocation = StandingRevocationCharacterFactory()

        # when
        response = self.client.delete(
            reverse(
                "standingsrequests:manage_revocations_write",
                args=[revocation.contact_id],
            )
        )

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFalse(StandingRevocation.objects.filter(pk=revocation.pk).exists())

    def test_should_not_allow_adding_tokens(self):
        # when
        response = self.client.get(reverse("esi:callback"))

        # then
        self.assertRedirects(
            response,
            reverse("authentication:dashboard"),
            fetch_redirect_response=False,
        )


class TestAccess(ManagePageTestCase):
    def test_should_redirect_to_login_when_not_logged_in(self):
        # when
        response = self._open_manage_page()

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertIn("login", response.url)

    def test_should_refuse_access_without_permission(self):
        for impersonated in (False, True):
            with self.subTest(impersonated=impersonated):
                # given
                self._login(UserMainRequestorFactory(), impersonated=impersonated)

                # when
                response = self._open_manage_page()

                # then
                self.assertEqual(response.status_code, HTTPStatus.FOUND)

    def test_should_refuse_access_without_main_character(self):
        # given
        user = UserMainApproverFactory()
        user.profile.main_character = None
        user.profile.save()
        self._login(user)

        # when
        response = self._open_manage_page()

        # then
        self.assertRedirects(
            response,
            reverse("authentication:dashboard"),
            fetch_redirect_response=False,
        )
