from unittest.mock import Mock, patch

from django.contrib.sessions.middleware import SessionMiddleware
from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory
from esi.models import Token

from allianceauth.tests.auth_utils import AuthUtils
from app_utils.testdata_factories import UserMainFactory
from app_utils.testing import NoSocketsTestCase, generate_invalid_pk

from standingsrequests.decorators import (
    cache_by_view_permission,
    token_required_by_state,
)
from standingsrequests.tests.factories import UserMainRequestorFactory

CORE_PATH = "standingsrequests.core"
MODULE_PATH = "standingsrequests.decorators"
REQUIRED_SCOPE = "abc"


class TestCacheByViewPermission(NoSocketsTestCase):
    def setUp(self):
        cache.clear()
        self.calls = 0

        @cache_by_view_permission
        def my_view(request):
            """My docstring."""
            self.calls += 1
            return HttpResponse(f"response {self.calls}")

        self.view = my_view
        self.user_with_permission = UserMainFactory(
            permissions__=["standingsrequests.view"]
        )
        self.user_without_permission = UserMainFactory()

    def _get(self, user, path="/dummy") -> str:
        request = RequestFactory().get(path)
        request.user = user
        return self.view(request).content.decode()

    def test_should_return_cached_response_to_same_user(self):
        for user in (self.user_with_permission, self.user_without_permission):
            with self.subTest(user=user):
                # given
                first = self._get(user)

                # when
                second = self._get(user)

                # then
                self.assertEqual(second, first)

    def test_should_share_cached_response_between_users_with_same_permission(self):
        for user, other in (
            (
                self.user_with_permission,
                UserMainFactory(permissions__=["standingsrequests.view"]),
            ),
            (self.user_without_permission, UserMainFactory()),
        ):
            with self.subTest(user=user):
                # given
                first = self._get(user)

                # when
                second = self._get(other)

                # then
                self.assertEqual(second, first)

    def test_should_not_share_cached_response_when_permission_differs(self):
        for user, other in (
            (self.user_with_permission, self.user_without_permission),
            (self.user_without_permission, self.user_with_permission),
        ):
            with self.subTest(user=user):
                # given
                cache.clear()
                first = self._get(user)

                # when
                second = self._get(other)

                # then
                self.assertNotEqual(second, first)

    def test_should_not_share_cached_response_between_urls(self):
        # given
        first = self._get(self.user_with_permission, "/first")

        # when
        second = self._get(self.user_with_permission, "/second")

        # then
        self.assertNotEqual(second, first)

    def test_should_keep_name_and_docstring_of_view(self):
        # when/then
        self.assertEqual(self.view.__name__, "my_view")
        self.assertEqual(self.view.__doc__, "My docstring.")


@patch(CORE_PATH + ".app_config.required_scopes_for_state")
@patch(MODULE_PATH + ".select_token", spec=True)
@patch(MODULE_PATH + ".sso_redirect", spec=True)
@patch(MODULE_PATH + "._check_callback")
class TestTokenRequiredByState(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = UserMainRequestorFactory(main_character__scopes=[REQUIRED_SCOPE])
        cls.factory = RequestFactory()

    def _generate_get_request(self):
        request = self.factory.get("https://www.example.com/my_view/")
        request.user = self.user
        middleware = SessionMiddleware(Mock())
        middleware.process_request(request)
        request.session.save()
        return request

    def _generate_post_request(self, data=None, user=None):
        request = self.factory.post("https://www.example.com/my_view/", data or {})
        request.user = user if user else self.user
        middleware = SessionMiddleware(Mock())
        middleware.process_request(request)
        request.session.save()
        return request

    def test_can_present_user_with_token_choices_when_token_matches(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=False)
        def my_view(request, tokens):
            return tokens

        mock_check_callback.return_value = None
        mock_required_scopes_for_state.return_value = [REQUIRED_SCOPE]

        response = my_view(self._generate_get_request())
        self.assertTrue(response, mock_select_token())

    def test_prompt_user_to_add_new_token_when_token_matches_not(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=False)
        def my_view(request, tokens):
            return tokens

        mock_check_callback.return_value = None
        mock_required_scopes_for_state.return_value = ["xyz"]

        response = my_view(self._generate_get_request())
        self.assertTrue(response, mock_sso_redirect())

    def test_proceeds_to_view_when_token_is_received(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=True)
        def my_view(request, token):
            return token

        token = self.user.token_set.first()
        mock_check_callback.return_value = token
        mock_required_scopes_for_state.return_value = [REQUIRED_SCOPE]

        response = my_view(self._generate_get_request())
        self.assertEqual(response, token)

    def test_user_has_selected_to_add_new_token(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=True)
        def my_view(request, token):
            return token

        mock_check_callback.return_value = None
        mock_required_scopes_for_state.return_value = [REQUIRED_SCOPE]

        data = {"_add": True}
        response = my_view(self._generate_post_request(data))

        self.assertEqual(response, mock_sso_redirect())

    def test_user_has_provided_a_new_token(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=True)
        def my_view(request, token):
            return token

        mock_check_callback.return_value = None
        mock_required_scopes_for_state.return_value = [REQUIRED_SCOPE]

        token = self.user.token_set.first()
        data = {"_token": token.pk}
        response = my_view(self._generate_post_request(data))

        self.assertEqual(response, token)

    def test_return_to_selection_if_provided_token_from_user_has_vanished(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=True)
        def my_view(request, token):
            return token

        mock_check_callback.return_value = None
        mock_required_scopes_for_state.return_value = [REQUIRED_SCOPE]

        data = {"_token": generate_invalid_pk(Token)}
        response = my_view(self._generate_post_request(data))

        self.assertEqual(response, mock_sso_redirect())

    def test_prompt_user_to_add_new_token_if_provided_has_wrong_scope(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=True)
        def my_view(request, token):
            return token

        mock_check_callback.return_value = None
        mock_required_scopes_for_state.return_value = ["xyz"]

        token = self.user.token_set.first()
        data = {"_token": token.pk}
        response = my_view(self._generate_post_request(data))

        self.assertEqual(response, mock_sso_redirect())

    def test_prompt_user_to_add_new_token_if_token_provided_with_wrong_user(
        self,
        mock_check_callback,
        mock_sso_redirect,
        mock_select_token,
        mock_required_scopes_for_state,
    ):
        @token_required_by_state(new=True)
        def my_view(request, token):
            return token

        mock_check_callback.return_value = None
        mock_required_scopes_for_state.return_value = ["xyz"]

        token = self.user.token_set.first()
        data = {"_token": token.pk}
        other_user = AuthUtils.create_user("Lex Luther")
        response = my_view(self._generate_post_request(data, user=other_user))

        self.assertEqual(response, mock_sso_redirect())
