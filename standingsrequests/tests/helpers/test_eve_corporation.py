import datetime as dt
import threading
from http import HTTPStatus
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pook

from django.core.cache import cache
from django.utils.timezone import now
from esi.errors import IncompleteResponseError, TokenInvalidError
from esi.exceptions import (
    ESIBucketLimitException,
    ESIErrorLimitException,
    HTTPServerError,
)
from esi.models import Token
from esi.openapi_clients import ESIClientProvider, esi_client_factory_sync
from eveuniverse.tests.testdata.factories_2 import EveEntityAllianceFactory

from app_utils.testdata_factories import EveCharacterFactory, EveCorporationInfoFactory
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingsrequests.helpers.eve_corporation import (
    EveCorporationHelper,
    user_can_request_corporation_standing,
    user_is_missing_corporation_tokens,
)
from standingsrequests.providers import spec_file
from standingsrequests.tests.factories import (
    EveCorporationHelperFactory,
    UserMainRequestorFactory,
    make_esi_url,
)
from standingsrequests.tests.utils import TestCaseWithClearCache

EVECORPORATION_PATH = "standingsrequests.helpers.eve_corporation"
APP_CONFIG_PATH = "standingsrequests.core.app_config"


def make_esi_corporation(alliance_id: int | None = None) -> SimpleNamespace:
    """Return a corporation as returned by the ESI client."""
    return SimpleNamespace(
        alliance_id=alliance_id,
        ceo_id=90000001,
        member_count=1,
        name="corporation",
        ticker="CORP",
    )


class TestEveCorporation(NoSocketsTestCase):
    def test_can_create(self):
        # given
        corporation = EveCorporationHelperFactory(
            corporation_id=98000001,
            corporation_name="Wayne Technologies",
            ticker="WYT",
            ceo_id=1003,
            member_count=3,
            alliance_id=99000001,
            alliance_name="Wayne Enterprises",
        )
        # when/then
        self.assertEqual(corporation.corporation_id, 98000001)
        self.assertEqual(corporation.corporation_name, "Wayne Technologies")
        self.assertEqual(corporation.ticker, "WYT")
        self.assertEqual(corporation.member_count, 3)
        self.assertEqual(corporation.alliance_id, 99000001)
        self.assertEqual(corporation.alliance_name, "Wayne Enterprises")

    def test_can_report_whether_corp_is_npc(self):
        cases = [
            (EveCorporationHelperFactory(corporation_id=1000134), True),
            (EveCorporationHelperFactory(corporation_id=98000001), False),
        ]
        for corporation, want in cases:
            self.assertEqual(corporation.is_npc, want)


@patch(EVECORPORATION_PATH + ".cache")
class TestEveCorporation_GetByID(TestCaseWithClearCache):
    @pook.on
    def test_get_corp_by_id_not_in_cache(self, mock_cache):
        # given
        alliance_id = 99000001
        alliance_name = "Wayne Enterprises"
        ceo_id = 90000001
        corporation_id = 98000001
        corporation_name = "Wayne Technologies"
        corporation_ticker = "WYT"
        member_count = 42
        EveEntityAllianceFactory(id=alliance_id, name=alliance_name)
        pook.get(
            make_esi_url(f"corporations/{corporation_id}"),
            reply=HTTPStatus.OK,
            response_json={
                "alliance_id": alliance_id,
                "ceo_id": ceo_id,
                "creator_id": 90000001,
                "member_count": member_count,
                "name": corporation_name,
                "tax_rate": 0,
                "ticker": corporation_ticker,
            },
        )
        mock_cache.get.return_value = None

        # when
        got = EveCorporationHelper.get_by_id(corporation_id)

        # then
        self.assertEqual(got.alliance_id, alliance_id)
        self.assertEqual(got.alliance_name, alliance_name)
        self.assertEqual(got.ceo_id, ceo_id)
        self.assertEqual(got.corporation_id, corporation_id)
        self.assertEqual(got.corporation_name, corporation_name)
        self.assertEqual(got.ticker, corporation_ticker)
        self.assertEqual(got.member_count, member_count)

        self.assertTrue(mock_cache.set.called)

    @pook.on
    def test_get_corp_by_id_not_in_cache_and_esi_failed(self, mock_cache):
        # given
        corporation_id = 98000001
        pook.get(
            make_esi_url(f"corporations/{corporation_id}"),
            reply=HTTPStatus.NOT_FOUND,
            response_json={"error": "some error"},
        )
        mock_cache.get.return_value = None

        # when
        obj = EveCorporationHelper.get_by_id(corporation_id)

        # then
        self.assertIsNone(obj)

    @pook.on
    def test_get_corp_by_id_in_cache(self, mock_cache):
        # given
        corporation = EveCorporationHelperFactory()
        mock_cache.get.return_value = corporation

        # when
        obj = EveCorporationHelper.get_by_id(corporation.corporation_id)

        # then
        self.assertEqual(obj, corporation)


class TestEveCorporation_FetchCorporationFromApi(TestCaseWithClearCache):
    @pook.on
    def test_can_fetch_corporation_from_api(self):
        # given
        alliance_id = 99000001
        alliance_name = "Wayne Enterprises"
        ceo_id = 90000001
        corporation_id = 98000001
        corporation_name = "Wayne Technologies"
        corporation_ticker = "WYT"
        member_count = 42
        EveEntityAllianceFactory(id=alliance_id, name=alliance_name)
        pook.get(
            make_esi_url(f"corporations/{corporation_id}"),
            reply=HTTPStatus.OK,
            response_json={
                "alliance_id": alliance_id,
                "ceo_id": ceo_id,
                "creator_id": 90000001,
                "member_count": member_count,
                "name": corporation_name,
                "tax_rate": 0,
                "ticker": corporation_ticker,
            },
        )

        # when
        got = EveCorporationHelper.fetch_corporation_from_api(corporation_id)

        # then
        self.assertEqual(got.alliance_id, alliance_id)
        self.assertEqual(got.alliance_name, alliance_name)
        self.assertEqual(got.ceo_id, ceo_id)
        self.assertEqual(got.corporation_id, corporation_id)
        self.assertEqual(got.corporation_name, corporation_name)
        self.assertEqual(got.ticker, corporation_ticker)
        self.assertEqual(got.member_count, member_count)

    @pook.on
    def test_should_return_none_when_request_failed(self):
        # given
        corporation_id = 98000001
        pook.get(
            make_esi_url(f"corporations/{corporation_id}"),
            reply=HTTPStatus.NOT_FOUND,
            response_json={"error": "some error"},
        )

        # when
        obj = EveCorporationHelper.get_by_id(corporation_id)

        # then
        self.assertIsNone(obj)


class TestEveCorporation_GetManyById(TestCaseWithClearCache):
    @pook.on
    def test_should_return_corporations(self):
        # given
        corporation_id_1 = 90000001
        corporation_id_2 = 90000002
        pook.get(
            make_esi_url(f"corporations/{corporation_id_1}"),
            reply=HTTPStatus.OK,
            response_json={
                "ceo_id": 90000001,
                "creator_id": 90000001,
                "member_count": 1,
                "name": "corp #90000001",
                "tax_rate": 0,
                "ticker": "string",
            },
        )
        pook.get(
            make_esi_url(f"corporations/{corporation_id_2}"),
            reply=HTTPStatus.OK,
            response_json={
                "ceo_id": 90000002,
                "creator_id": 90000002,
                "member_count": 1,
                "name": "corp 90000002",
                "tax_rate": 0,
                "ticker": "string",
            },
        )

        # when
        result = EveCorporationHelper.get_many_by_id(
            [corporation_id_1, corporation_id_2]
        )

        # then
        got = {obj.corporation_id for obj in result}
        self.assertSetEqual(got, {corporation_id_1, corporation_id_2})
        self.assertTrue(pook.isdone())


@patch("esi.openapi_clients.EsiOperation.result")
class TestEveCorporation_FetchCorporationFromApi_EsiProblems(NoSocketsTestCase):
    def test_should_return_none_when_error_limit_is_reached(
        self, mock_esi_result: MagicMock
    ):
        # given
        mock_esi_result.side_effect = ESIErrorLimitException(reset=10)

        # when
        got = EveCorporationHelper.fetch_corporation_from_api(98000001)

        # then
        self.assertIsNone(got)

    def test_should_return_none_when_bucket_limit_is_reached(
        self, mock_esi_result: MagicMock
    ):
        # given
        mock_esi_result.side_effect = ESIBucketLimitException(
            bucket=MagicMock(), reset=10
        )

        # when
        got = EveCorporationHelper.fetch_corporation_from_api(98000001)

        # then
        self.assertIsNone(got)

    def test_should_return_none_when_alliance_name_can_not_be_resolved(
        self, mock_esi_result: MagicMock
    ):
        # given
        mock_esi_result.return_value = make_esi_corporation(alliance_id=99000001)

        # when
        with patch(
            EVECORPORATION_PATH + ".EveEntity.objects.resolve_name",
            side_effect=HTTPServerError(503, {}, None),
        ):
            got = EveCorporationHelper.fetch_corporation_from_api(98000001)

        # then
        self.assertIsNone(got)

    def test_should_return_none_when_limit_is_reached_for_alliance_name(
        self, mock_esi_result: MagicMock
    ):
        # given
        mock_esi_result.return_value = make_esi_corporation(alliance_id=99000001)

        # when
        with patch(
            EVECORPORATION_PATH + ".EveEntity.objects.resolve_name",
            side_effect=ESIErrorLimitException(reset=10),
        ):
            got = EveCorporationHelper.fetch_corporation_from_api(98000001)

        # then
        self.assertIsNone(got)

    def test_should_return_corporation_with_alliance(self, mock_esi_result: MagicMock):
        # given
        alliance = EveEntityAllianceFactory()
        mock_esi_result.return_value = make_esi_corporation(alliance_id=alliance.id)

        # when
        got = EveCorporationHelper.fetch_corporation_from_api(98000001)

        # then
        self.assertEqual(got.corporation_id, 98000001)
        self.assertEqual(got.alliance_id, alliance.id)
        self.assertEqual(got.alliance_name, alliance.name)


class TestEveCorporation_GetManyById_EsiProblems(TestCaseWithClearCache):
    def setUp(self):
        cache.clear()

    @staticmethod
    def _mock_esi_corporation(corporation_id: int):
        pook.get(
            make_esi_url(f"corporations/{corporation_id}"),
            reply=HTTPStatus.OK,
            response_json={
                "ceo_id": 90000001,
                "creator_id": 90000001,
                "member_count": 1,
                "name": f"corp #{corporation_id}",
                "tax_rate": 0,
                "ticker": "string",
            },
        )

    def _get_ids(self, *corporation_ids: int) -> set[int]:
        return {
            obj.corporation_id
            for obj in EveCorporationHelper.get_many_by_id(corporation_ids)
        }

    def _get_ids_when_fetching_raises(self, ex: Exception) -> set[int]:
        """Fetch two corporations, of which only the second can be fetched."""

        def result(operation, **_kwargs):
            if operation._kwargs["corporation_id"] == 98000002:
                return make_esi_corporation()
            raise ex

        with patch("esi.openapi_clients.EsiOperation.result", result):
            return self._get_ids(98000001, 98000002)

    @pook.on
    def test_should_skip_corporation_when_esi_returns_server_error(self):
        # given
        pook.get(
            make_esi_url("corporations/98000001"),
            reply=HTTPStatus.INTERNAL_SERVER_ERROR,
            response_json={"error": "some error"},
        )
        self._mock_esi_corporation(98000002)

        # when
        got = self._get_ids(98000001, 98000002)

        # then
        self.assertEqual(got, {98000002})

    @pook.on
    def test_should_return_nothing_when_esi_is_down(self):
        # given
        for corporation_id in (98000001, 98000002):
            pook.get(
                make_esi_url(f"corporations/{corporation_id}"),
                reply=HTTPStatus.INTERNAL_SERVER_ERROR,
                response_json={"error": "some error"},
            )

        # when
        got = self._get_ids(98000001, 98000002)

        # then
        self.assertEqual(got, set())

    def test_should_skip_corporation_when_error_limit_is_reached(self):
        # when
        got = self._get_ids_when_fetching_raises(ESIErrorLimitException(reset=10))

        # then
        self.assertEqual(got, {98000002})

    def test_should_skip_corporation_when_bucket_limit_is_reached(self):
        # when
        got = self._get_ids_when_fetching_raises(
            ESIBucketLimitException(bucket=MagicMock(), reset=10)
        )

        # then
        self.assertEqual(got, {98000002})

    @patch("esi.openapi_clients.EsiOperation.result")
    def test_should_return_cached_corporations_without_calling_esi(
        self, mock_esi_result: MagicMock
    ):
        # given
        mock_esi_result.side_effect = ESIErrorLimitException(reset=10)
        corporation = EveCorporationHelper(corporation_id=98000001)
        cache.set(EveCorporationHelper._get_cache_key(98000001), corporation)

        # when
        got = self._get_ids(98000001)

        # then
        self.assertEqual(got, {98000001})
        self.assertFalse(mock_esi_result.called)

    @pook.on
    def test_should_build_esi_client_once_before_starting_threads(self):
        # given
        corporation_ids = {98000001, 98000002, 98000003}
        for corporation_id in corporation_ids:
            self._mock_esi_corporation(corporation_id)
        new_provider = ESIClientProvider(
            compatibility_date="2025-12-16",
            ua_appname="test",
            ua_version="1",
            operations=["GetCorporationsCorporationId"],
            spec_file=spec_file,
        )
        building_threads = []

        def build_client(*args, **kwargs):
            building_threads.append(threading.current_thread())
            return esi_client_factory_sync(*args, **kwargs)

        # when
        with (
            patch(EVECORPORATION_PATH + ".esi", new_provider),
            patch("esi.openapi_clients.esi_client_factory_sync", build_client),
        ):
            got = self._get_ids(*corporation_ids)

        # then
        self.assertEqual(got, corporation_ids)
        self.assertEqual(building_threads, [threading.current_thread()])


class TestEveCorporation_MemberTokensCountForUser(NoSocketsTestCase):
    def test_should_count_valid_characters_only(self):
        # given
        scope_name = "special-scope"
        corporation = EveCorporationInfoFactory()
        corporation_2 = EveCorporationHelperFactory(corporation=corporation)
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )
        add_character_to_user(
            user, EveCharacterFactory(corporation=corporation), scopes=[scope_name]
        )  # same corp and valid scope
        add_character_to_user(
            user, EveCharacterFactory(corporation=corporation)
        )  # same corp, but invalid scope
        add_character_to_user(user, EveCharacterFactory())  # different corp

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": {scope_name}}):
            result = corporation_2.member_tokens_count_for_user(user)

        # then
        self.assertEqual(result, 2)


class TestEveCorporation_UserHasAllMemberTokens(NoSocketsTestCase):
    def test_should_confirm_when_user_has_all_tokens(self):
        # given
        scope_name = "special-scope"
        corporation = EveCorporationInfoFactory(member_count=2)
        corporation_2 = EveCorporationHelperFactory(corporation=corporation)
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )
        add_character_to_user(
            user, EveCharacterFactory(corporation=corporation), scopes=[scope_name]
        )  # same corp and valid scope

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": {scope_name}}):
            got = corporation_2.user_has_all_member_tokens(user)

        # then
        self.assertTrue(got)

    def test_should_deny_when_not_all_members_in_auth(self):
        # given
        scope_name = "special-scope"
        corporation = EveCorporationInfoFactory(member_count=2)
        corporation_2 = EveCorporationHelperFactory(corporation=corporation)
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": {scope_name}}):
            got = corporation_2.user_has_all_member_tokens(user)

        # then
        self.assertFalse(got)

    def test_should_deny_when_not_all_members_with_correct_scope(self):
        # given
        scope_name = "special-scope"
        corporation = EveCorporationInfoFactory(member_count=2)
        corporation_2 = EveCorporationHelperFactory(corporation=corporation)
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )
        add_character_to_user(
            user, EveCharacterFactory(corporation=corporation), scopes=["invalid-scope"]
        )

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": {scope_name}}):
            got = corporation_2.user_has_all_member_tokens(user)

        # then
        self.assertFalse(got)


@patch(EVECORPORATION_PATH + ".EveCorporationHelper.get_by_id")
class TestUserCanRequestCorporationStanding(NoSocketsTestCase):
    def test_should_confirm_when_user_owns_all_members(self, mock_get_corp_by_id):
        # given
        scope_name = "special_scope"
        corporation = EveCorporationInfoFactory(member_count=2)
        mock_get_corp_by_id.return_value = EveCorporationHelperFactory(
            corporation=corporation
        )
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )
        add_character_to_user(
            user, EveCharacterFactory(corporation=corporation), scopes=[scope_name]
        )

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": [scope_name]}):
            got = user_can_request_corporation_standing(
                user, corporation.corporation_id
            )

        # then
        self.assertTrue(got)

    def test_should_deny_when_user_does_not_own_all_members(self, mock_get_corp_by_id):
        # given
        scope_name = "special_scope"
        corporation = EveCorporationInfoFactory(member_count=2)
        mock_get_corp_by_id.return_value = EveCorporationHelperFactory(
            corporation=corporation
        )
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": [scope_name]}):
            got = user_can_request_corporation_standing(
                user, corporation.corporation_id
            )

        # then
        self.assertFalse(got)

    def test_should_deny_when_user_owns_all_members_but_some_scopes_are_incorrect(
        self, mock_get_corp_by_id
    ):
        # given
        scope_name = "special_scope"
        corporation = EveCorporationInfoFactory(member_count=2)
        mock_get_corp_by_id.return_value = EveCorporationHelperFactory(
            corporation=corporation
        )
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )
        add_character_to_user(
            user, EveCharacterFactory(corporation=corporation), scopes=["incorrect"]
        )

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": [scope_name]}):
            got = user_can_request_corporation_standing(
                user, corporation.corporation_id
            )

        # then
        self.assertFalse(got)

    def test_should_deny_when_some_members_are_owned_by_another_user(
        self, mock_get_corp_by_id
    ):
        # given
        scope_name = "special_scope"
        corporation = EveCorporationInfoFactory(member_count=2)
        mock_get_corp_by_id.return_value = EveCorporationHelperFactory(
            corporation=corporation
        )
        user = UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )
        UserMainRequestorFactory(
            main_character__character=EveCharacterFactory(corporation=corporation),
            main_character__scopes=[scope_name],
        )

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": [scope_name]}):
            got = user_can_request_corporation_standing(
                user, corporation.corporation_id
            )

        # then
        self.assertFalse(got)

    def test_should_deny_when_corporation_can_not_be_fetched(self, mock_get_corp_by_id):
        # given
        mock_get_corp_by_id.return_value = None
        user = UserMainRequestorFactory()

        # when
        got = user_can_request_corporation_standing(user, 98000001)

        # then
        self.assertFalse(got)


@patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": ["special_scope"]})
@patch(EVECORPORATION_PATH + ".EveCorporationHelper.get_by_id")
class TestUserIsMissingCorporationTokens(NoSocketsTestCase):
    """The corporation has two members, which both belong to the same user."""

    def setUp(self):
        corporation = EveCorporationInfoFactory(member_count=2)
        self.corporation = EveCorporationHelperFactory(corporation=corporation)
        self.main = EveCharacterFactory(corporation=corporation)
        self.alt = EveCharacterFactory(corporation=corporation)
        self.user = UserMainRequestorFactory(
            main_character__character=self.main,
            main_character__scopes=["special_scope"],
        )
        add_character_to_user(self.user, self.alt, scopes=["special_scope"])

    def _is_missing_tokens(
        self, refresh_errors: dict[int, Exception | None] | None = None
    ):
        """Check for missing tokens with expired tokens for the given characters.

        Refreshing a token raises the given error or succeeds when it is None.
        """
        errors = refresh_errors or {}
        Token.objects.filter(character_id__in=errors).update(
            created=now() - dt.timedelta(days=1)
        )

        def refresh(token):
            if error := errors[token.character_id]:
                raise error

        with patch.object(Token, "refresh", refresh):
            return user_is_missing_corporation_tokens(
                self.user, self.corporation.corporation_id
            )

    def test_should_be_false_when_all_tokens_are_valid(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation

        # when
        got = self._is_missing_tokens()

        # then
        self.assertFalse(got)

    def test_should_be_true_when_a_token_is_missing(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation
        Token.objects.filter(character_id=self.alt.character_id).delete()

        # when
        got = self._is_missing_tokens()

        # then
        self.assertTrue(got)

    def test_should_be_true_when_a_token_lacks_scopes(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation
        Token.objects.get(character_id=self.alt.character_id).scopes.clear()

        # when
        got = self._is_missing_tokens()

        # then
        self.assertTrue(got)

    def test_should_be_true_when_a_token_was_rejected(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation

        # when
        got = self._is_missing_tokens({self.alt.character_id: TokenInvalidError()})

        # then
        self.assertTrue(got)

    def test_should_be_false_when_tokens_can_not_be_refreshed(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation

        # when
        got = self._is_missing_tokens(
            {
                self.main.character_id: IncompleteResponseError(),
                self.alt.character_id: IncompleteResponseError(),
            }
        )

        # then
        self.assertFalse(got)

    def test_should_be_true_when_one_is_rejected_and_one_can_not_be_refreshed(
        self, mock_get_by_id
    ):
        # given
        mock_get_by_id.return_value = self.corporation

        # when
        got = self._is_missing_tokens(
            {
                self.main.character_id: IncompleteResponseError(),
                self.alt.character_id: TokenInvalidError(),
            }
        )

        # then
        self.assertTrue(got)

    def test_should_be_true_when_a_member_is_not_in_auth(self, mock_get_by_id):
        # given
        self.corporation.member_count = 3
        mock_get_by_id.return_value = self.corporation

        # when
        got = self._is_missing_tokens()

        # then
        self.assertTrue(got)

    def test_should_be_false_when_corporation_can_not_be_fetched(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = None
        Token.objects.filter(user=self.user).delete()

        # when
        got = self._is_missing_tokens()

        # then
        self.assertFalse(got)

    def test_should_be_false_when_expired_tokens_can_be_refreshed(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation

        # when
        got = self._is_missing_tokens(
            {self.main.character_id: None, self.alt.character_id: None}
        )

        # then
        self.assertFalse(got)

    def test_should_be_true_when_one_is_missing_and_one_can_not_be_refreshed(
        self, mock_get_by_id
    ):
        # given
        mock_get_by_id.return_value = self.corporation
        Token.objects.filter(character_id=self.alt.character_id).delete()

        # when
        got = self._is_missing_tokens(
            {self.main.character_id: IncompleteResponseError()}
        )

        # then
        self.assertTrue(got)

    def test_should_keep_tokens_which_can_not_be_refreshed_only(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation

        # when
        self._is_missing_tokens(
            {
                self.main.character_id: IncompleteResponseError(),
                self.alt.character_id: TokenInvalidError(),
            }
        )

        # then
        self.assertEqual(Token.objects.get().character_id, self.main.character_id)

    def test_should_be_true_when_a_member_belongs_to_other_user(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation
        add_character_to_user(
            UserMainRequestorFactory(), self.alt, scopes=["special_scope"]
        )

        # when
        got = self._is_missing_tokens()

        # then
        self.assertTrue(got)

    def test_should_be_true_when_corporation_is_closed(self, mock_get_by_id):
        # given
        self.corporation.member_count = 0
        mock_get_by_id.return_value = self.corporation

        # when
        got = self._is_missing_tokens()

        # then
        self.assertTrue(got)

    def test_should_be_false_when_no_scopes_are_required(self, mock_get_by_id):
        # given
        mock_get_by_id.return_value = self.corporation
        for token in Token.objects.filter(user=self.user):
            token.scopes.clear()

        # when
        with patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": []}):
            got = self._is_missing_tokens()

        # then
        self.assertFalse(got)
