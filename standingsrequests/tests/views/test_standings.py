from http import HTTPStatus
from unittest.mock import patch

import pook

from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import RequestFactory
from django.urls import reverse
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCorporationFactory,
)

from app_utils.testdata_factories import (
    EveAllianceInfoFactory,
    EveCharacterFactory,
    EveCorporationInfoFactory,
    UserMainFactory,
)
from app_utils.testing import (
    NoSocketsTestCase,
    add_character_to_user,
    response_text,
)

from standingsrequests.models import CharacterAffiliation
from standingsrequests.tests.factories import (
    CharacterAffiliationFactory,
    ContactAllianceFactory,
    ContactCharacterFactory,
    ContactCorporationFactory,
    ContactSetFactory,
    CorporationDetailsFactory,
    StandingRequestCorporationFactory,
    StateFactory,
    make_esi_url,
)
from standingsrequests.tests.utils import (
    TestCaseWithClearCache,
    json_response_to_dict_2,
)
from standingsrequests.views import standings

TEST_SCOPE = "publicData"
STANDINGS_ALLIANCE_ID = 98_000_123
STANDINGS_API_CHARID = 90_000_123

APP_CONFIG_PATH = "standingsrequests.core.app_config"


@patch(APP_CONFIG_PATH + ".SR_OPERATION_MODE", "alliance")
@patch(APP_CONFIG_PATH + ".STANDINGS_API_CHARID", STANDINGS_API_CHARID)
class TestStandingsView(NoSocketsTestCase):
    def test_should_open_page_when_user_is_requestor(self):
        # given
        cs = ContactSetFactory()
        EveCharacterFactory(
            character_id=STANDINGS_API_CHARID, alliance_id=STANDINGS_ALLIANCE_ID
        )
        owner_alliance = EveEntityAllianceFactory(id=STANDINGS_ALLIANCE_ID)
        user = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
            ]
        )
        self.client.force_login(user)

        # when
        response = self.client.get(reverse("standingsrequests:standings"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response.context["lastUpdate"], cs.date)
        self.assertEqual(response.context["organization"], owner_alliance)
        self.assertFalse(response.context["show_mains"])

    def test_should_open_page_when_user_is_requestor_and_can_view_standings(self):
        # given
        cs = ContactSetFactory()
        EveCharacterFactory(
            character_id=STANDINGS_API_CHARID, alliance_id=STANDINGS_ALLIANCE_ID
        )
        owner_alliance = EveEntityAllianceFactory(id=STANDINGS_ALLIANCE_ID)
        user = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
                "standingsrequests.view",
            ]
        )
        self.client.force_login(user)

        # when
        response = self.client.get(reverse("standingsrequests:standings"))

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response.context["lastUpdate"], cs.date)
        self.assertEqual(response.context["organization"], owner_alliance)
        self.assertTrue(response.context["show_mains"])

    def test_should_show_message_when_no_contact_set(self):
        # given
        user = UserMainFactory(permissions__=["standingsrequests.request_standings"])
        self.client.force_login(user)

        # when
        response = self.client.get(reverse("standingsrequests:standings"))

        # then
        self.assertContains(response, "Not yet initialized")


class TestCharacterStandingsData(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()
        cs = ContactSetFactory()
        alliance = EveAllianceInfoFactory(alliance_id=STANDINGS_ALLIANCE_ID)
        cls.state = StateFactory(member_alliances=[alliance])

        cls.main_1 = EveCharacterFactory(
            corporation=EveCorporationInfoFactory(alliance=alliance)
        )
        cls.contact_1 = ContactCharacterFactory(
            contact_set=cs, contact_id=cls.main_1.character_id, standing=10.0
        )
        CharacterAffiliationFactory(is_eve_character=True, eve_character=cls.main_1)
        user_1 = UserMainFactory(
            main_character__character=cls.main_1, main_character__scopes=[TEST_SCOPE]
        )

        cls.alt = EveCharacterFactory()
        cls.contact_2 = ContactCharacterFactory(
            contact_set=cs, contact_id=cls.alt.character_id, standing=5.0
        )
        CharacterAffiliationFactory(is_eve_character=True, eve_character=cls.alt)
        add_character_to_user(user_1, cls.alt, scopes=[TEST_SCOPE])

        cls.contact_3 = ContactCharacterFactory(contact_set=cs, standing=-5.0)
        cls.ca_3 = CharacterAffiliationFactory(character__id=cls.contact_3.contact_id)

        ContactCorporationFactory(contact_set=cs)  # should not appear in response

    def setUp(self):
        cache.clear()

    def test_should_return_contacts_and_identify_mains_when_user_has_permission(self):
        # given
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
                "standingsrequests.view",
            ]
        )
        request = self.factory.get(
            reverse("standingsrequests:character_standings_data")
        )
        request.user = requestor

        # when
        response = standings.character_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "character_id")
        expected = {
            self.contact_1.contact_id,
            self.contact_2.contact_id,
            self.contact_3.contact_id,
        }
        self.assertSetEqual(set(data.keys()), expected)

        data_1 = data[self.contact_1.contact_id]
        self.assertEqual(data_1["character_id"], self.contact_1.contact_id)
        self.assertEqual(data_1["character_name_html"]["sort"], self.contact_1.name)
        self.assertEqual(data_1["main_character_name"], self.main_1.character_name)
        self.assertEqual(data_1["corporation_name"], self.main_1.corporation_name)
        self.assertEqual(data_1["alliance_name"], self.main_1.alliance_name)
        self.assertEqual(data_1["standing"], 10.0)
        self.assertEqual(data_1["state"], self.state.name)

        data_2 = data[self.contact_2.contact_id]
        self.assertEqual(data_2["character_id"], self.contact_2.contact_id)
        self.assertEqual(data_2["character_name_html"]["sort"], self.contact_2.name)
        self.assertEqual(data_2["main_character_name"], self.main_1.character_name)
        self.assertEqual(data_2["corporation_name"], self.alt.corporation_name)
        self.assertEqual(data_2["alliance_name"], self.alt.alliance_name)
        self.assertEqual(data_2["standing"], 5.0)
        self.assertEqual(data_2["state"], self.state.name)

        data_3 = data[self.contact_3.contact_id]
        self.assertEqual(data_3["character_id"], self.contact_3.contact_id)
        self.assertEqual(
            data_3["character_name_html"]["sort"], self.contact_3.eve_entity.name
        )
        self.assertEqual(data_3["main_character_name"], "-")
        self.assertEqual(data_3["corporation_name"], self.ca_3.corporation.name)
        self.assertEqual(data_3["alliance_name"], self.ca_3.alliance.name)
        self.assertEqual(data_3["standing"], -5.0)
        self.assertEqual(data_3["state"], "-")

    def test_should_return_contacts_and_not_identify_mains_when_no_permission(self):
        # given
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
            ]
        )
        request = self.factory.get(
            reverse("standingsrequests:character_standings_data")
        )
        request.user = requestor

        # when
        response = standings.character_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "character_id")
        expected = {
            self.contact_1.contact_id,
            self.contact_2.contact_id,
            self.contact_3.contact_id,
        }
        self.assertSetEqual(set(data.keys()), expected)

        data_1 = data[self.contact_1.contact_id]
        self.assertEqual(data_1["character_id"], self.contact_1.contact_id)
        self.assertEqual(data_1["character_name_html"]["sort"], self.contact_1.name)
        self.assertEqual(data_1["main_character_name"], "")
        self.assertEqual(data_1["corporation_name"], self.main_1.corporation_name)
        self.assertEqual(data_1["alliance_name"], self.main_1.alliance_name)
        self.assertEqual(data_1["standing"], 10.0)
        self.assertEqual(data_1["state"], "")

        data_2 = data[self.contact_2.contact_id]
        self.assertEqual(data_2["character_id"], self.contact_2.contact_id)
        self.assertEqual(data_2["character_name_html"]["sort"], self.contact_2.name)
        self.assertEqual(data_2["main_character_name"], "")
        self.assertEqual(data_2["corporation_name"], self.alt.corporation_name)
        self.assertEqual(data_2["alliance_name"], self.alt.alliance_name)
        self.assertEqual(data_2["standing"], 5.0)
        self.assertEqual(data_2["state"], "")

        data_3 = data[self.contact_3.contact_id]
        self.assertEqual(data_3["character_id"], self.contact_3.contact_id)
        self.assertEqual(
            data_3["character_name_html"]["sort"], self.contact_3.eve_entity.name
        )
        self.assertEqual(data_3["main_character_name"], "")
        self.assertEqual(data_3["corporation_name"], self.ca_3.corporation.name)
        self.assertEqual(data_3["alliance_name"], self.ca_3.alliance.name)
        self.assertEqual(data_3["standing"], -5.0)
        self.assertEqual(data_3["state"], "")


class TestCorporationStandingsData(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()
        cs = ContactSetFactory()
        alliance = EveAllianceInfoFactory(alliance_id=STANDINGS_ALLIANCE_ID)
        cls.state = StateFactory(member_alliances=[alliance])

        cls.main_1 = EveCharacterFactory(
            corporation=EveCorporationInfoFactory(alliance=alliance)
        )
        cls.contact_1 = ContactCorporationFactory(
            contact_set=cs, contact_id=cls.main_1.corporation_id, standing=10.0
        )
        CorporationDetailsFactory(eve_corporation=cls.main_1.corporation)
        user_1 = UserMainFactory(
            main_character__character=cls.main_1, main_character__scopes=[TEST_SCOPE]
        )
        StandingRequestCorporationFactory(
            contact_id=cls.contact_1.contact_id, user=user_1
        )

        cls.alt = EveCharacterFactory()
        cls.contact_2 = ContactCorporationFactory(
            contact_set=cs, contact_id=cls.alt.corporation_id, standing=5.0
        )
        CorporationDetailsFactory(eve_corporation=cls.alt.corporation)
        add_character_to_user(user_1, cls.alt, scopes=[TEST_SCOPE])
        StandingRequestCorporationFactory(
            contact_id=cls.contact_2.contact_id, user=user_1
        )

        cls.contact_3 = ContactCorporationFactory(contact_set=cs, standing=-5.0)
        cls.ca_3 = CorporationDetailsFactory(corporation=cls.contact_3.eve_entity)

        ContactCharacterFactory(contact_set=cs)  # should not appear in response

    def setUp(self):
        cache.clear()

    def test_should_return_contacts_and_identify_mains_when_user_has_permission(self):
        # given
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
                "standingsrequests.view",
            ]
        )
        request = self.factory.get(
            reverse("standingsrequests:corporation_standings_data")
        )
        request.user = requestor

        # when
        response = standings.corporation_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "corporation_id")
        expected = {
            self.contact_1.contact_id,
            self.contact_2.contact_id,
            self.contact_3.contact_id,
        }
        self.assertSetEqual(set(data.keys()), expected)

        data_1 = data[self.contact_1.contact_id]
        self.assertEqual(data_1["alliance_name"], self.main_1.alliance_name)
        self.assertEqual(data_1["corporation_id"], self.contact_1.contact_id)
        self.assertEqual(data_1["corporation_html"]["sort"], self.contact_1.name)
        self.assertEqual(data_1["main_character_name"], self.main_1.character_name)
        self.assertEqual(data_1["standing"], 10.0)
        self.assertEqual(data_1["state"], self.state.name)

        data_2 = data[self.contact_2.contact_id]
        self.assertEqual(data_2["alliance_name"], self.alt.alliance_name)
        self.assertEqual(data_2["corporation_id"], self.contact_2.contact_id)
        self.assertEqual(data_2["corporation_html"]["sort"], self.contact_2.name)
        self.assertEqual(data_2["main_character_name"], self.main_1.character_name)
        self.assertEqual(data_2["standing"], 5.0)
        self.assertEqual(data_2["state"], self.state.name)

        data_3 = data[self.contact_3.contact_id]
        self.assertEqual(data_3["corporation_id"], self.contact_3.contact_id)
        self.assertEqual(
            data_3["corporation_html"]["sort"], self.contact_3.eve_entity.name
        )
        self.assertEqual(data_3["main_character_name"], "-")
        self.assertEqual(data_3["alliance_name"], self.ca_3.alliance.name)
        self.assertEqual(data_3["standing"], -5.0)
        self.assertEqual(data_3["state"], "-")

    def test_should_return_contacts_and_not_identify_mains_when_no_permission(self):
        # given
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
            ]
        )
        request = self.factory.get(
            reverse("standingsrequests:corporation_standings_data")
        )
        request.user = requestor

        # when
        response = standings.corporation_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "corporation_id")
        expected = {
            self.contact_1.contact_id,
            self.contact_2.contact_id,
            self.contact_3.contact_id,
        }
        self.assertSetEqual(set(data.keys()), expected)

        data_1 = data[self.contact_1.contact_id]
        self.assertEqual(data_1["alliance_name"], self.main_1.alliance_name)
        self.assertEqual(data_1["corporation_id"], self.contact_1.contact_id)
        self.assertEqual(data_1["corporation_html"]["sort"], self.contact_1.name)
        self.assertEqual(data_1["main_character_name"], "")
        self.assertEqual(data_1["standing"], 10.0)
        self.assertEqual(data_1["state"], "")

        data_2 = data[self.contact_2.contact_id]
        self.assertEqual(data_2["alliance_name"], self.alt.alliance_name)
        self.assertEqual(data_2["corporation_id"], self.contact_2.contact_id)
        self.assertEqual(data_2["corporation_html"]["sort"], self.contact_2.name)
        self.assertEqual(data_2["main_character_name"], "")
        self.assertEqual(data_2["standing"], 5.0)
        self.assertEqual(data_2["state"], "")

        data_3 = data[self.contact_3.contact_id]
        self.assertEqual(data_3["corporation_id"], self.contact_3.contact_id)
        self.assertEqual(
            data_3["corporation_html"]["sort"], self.contact_3.eve_entity.name
        )
        self.assertEqual(data_3["main_character_name"], "")
        self.assertEqual(data_3["alliance_name"], self.ca_3.alliance.name)
        self.assertEqual(data_3["standing"], -5.0)
        self.assertEqual(data_3["state"], "")


class TestAllianceStandingsData(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()

    def setUp(self):
        cache.clear()

    def test_normal(self):
        # given
        cs = ContactSetFactory()
        contact = ContactAllianceFactory(contact_set=cs)
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
            ]
        )
        request = self.factory.get(reverse("standingsrequests:alliance_standings_data"))
        request.user = requestor

        # when
        response = standings.alliance_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "alliance_id")
        self.assertSetEqual(set(data.keys()), {contact.contact_id})

        data = data[contact.contact_id]
        self.assertEqual(data["alliance_id"], contact.contact_id)
        self.assertEqual(data["alliance_html"]["sort"], contact.name)
        self.assertEqual(data["standing"], contact.standing)


class TestEmptyData(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.factory = RequestFactory()

    def setUp(self):
        cache.clear()

    def test_should_return_empty_character_standing_data_when_no_contact_set(self):
        # given
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
            ]
        )
        request = self.factory.get(
            reverse("standingsrequests:character_standings_data")
        )
        request.user = requestor

        # when
        response = standings.character_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "character_id")
        self.assertFalse(data)

    def test_should_return_empty_corporation_standing_data_when_no_contact_set(self):
        # given
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
            ]
        )
        request = self.factory.get(
            reverse("standingsrequests:corporation_standings_data")
        )
        request.user = requestor

        # when
        response = standings.corporation_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "corporation_id")
        self.assertFalse(data)

    def test_should_return_empty_alliance_data_when_no_contact_set(self):
        # given
        requestor = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
            ]
        )
        request = self.factory.get(reverse("standingsrequests:alliance_standings_data"))
        request.user = requestor

        # when
        response = standings.alliance_standings_data(request)

        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)
        data = json_response_to_dict_2(response, "alliance_id")
        self.assertFalse(data)


class TestCharacterStandingsDataAfterUpdateFromESI(TestCaseWithClearCache):
    @pook.on
    def test_should_still_show_main_and_state(self):
        # given
        main = EveCharacterFactory()
        contact = ContactCharacterFactory(contact_id=main.character_id)
        CharacterAffiliationFactory(is_eve_character=True, eve_character=main)
        owner = UserMainFactory(main_character__character=main)
        corporation = EveEntityCorporationFactory()
        pook.post(
            make_esi_url("characters/affiliation"),
            reply=HTTPStatus.OK,
            response_json=[
                {
                    "character_id": contact.contact_id,
                    "corporation_id": corporation.id,
                }
            ],
        )
        CharacterAffiliation.objects.update_from_esi()
        self.client.force_login(
            UserMainFactory(
                permissions__=[
                    "standingsrequests.request_standings",
                    "standingsrequests.view",
                ]
            )
        )

        # when
        response = self.client.get(
            reverse("standingsrequests:character_standings_data")
        )

        # then
        data = json_response_to_dict_2(response, "character_id")[contact.contact_id]
        self.assertEqual(data["corporation_name"], corporation.name)
        self.assertEqual(data["main_character_name"], main.character_name)
        self.assertEqual(data["state"], owner.profile.state.name)


class TestStandingsDataCaching(NoSocketsTestCase):
    def setUp(self):
        cache.clear()

    def test_should_not_show_cached_mains_of_characters_without_permission(self):
        # given
        main = EveCharacterFactory()
        contact = ContactCharacterFactory(
            contact_set=ContactSetFactory(), contact_id=main.character_id
        )
        CharacterAffiliationFactory(is_eve_character=True, eve_character=main)
        UserMainFactory(main_character__character=main)
        url = reverse("standingsrequests:character_standings_data")
        self._load_page_as_user_with_view_permission(url)
        self.client.force_login(
            UserMainFactory(permissions__=["standingsrequests.request_standings"])
        )

        # when
        response = self.client.get(url)

        # then
        data = json_response_to_dict_2(response, "character_id")
        self.assertEqual(data[contact.contact_id]["main_character_name"], "")
        self.assertEqual(data[contact.contact_id]["state"], "")

    def test_should_not_show_cached_mains_of_corporations_without_permission(self):
        # given
        contact = ContactCorporationFactory(contact_set=ContactSetFactory())
        CorporationDetailsFactory(corporation=contact.eve_entity)
        StandingRequestCorporationFactory(
            contact_id=contact.contact_id, user=UserMainFactory()
        )
        url = reverse("standingsrequests:corporation_standings_data")
        self._load_page_as_user_with_view_permission(url)
        self.client.force_login(
            UserMainFactory(permissions__=["standingsrequests.request_standings"])
        )

        # when
        response = self.client.get(url)

        # then
        data = json_response_to_dict_2(response, "corporation_id")
        self.assertEqual(data[contact.contact_id]["main_character_name"], "")
        self.assertEqual(data[contact.contact_id]["state"], "")

    def test_should_follow_permission_changes_immediately(self):
        # given
        main = EveCharacterFactory()
        user = UserMainFactory(main_character__character=main)
        contact_set = ContactSetFactory()
        ContactCharacterFactory(contact_set=contact_set, contact_id=main.character_id)
        CharacterAffiliationFactory(eve_character=main, is_eve_character=True)
        corporation = ContactCorporationFactory(contact_set=contact_set)
        StandingRequestCorporationFactory(user=user, contact_id=corporation.contact_id)
        permission = Permission.objects.get(
            content_type__app_label="standingsrequests", codename="view"
        )
        for view_name in ("character_standings_data", "corporation_standings_data"):
            for had_permission in (True, False):
                with self.subTest(view_name=view_name, had_permission=had_permission):
                    # given
                    cache.clear()
                    url = reverse(f"standingsrequests:{view_name}")
                    requestor = UserMainFactory(
                        permissions__=["standingsrequests.request_standings"]
                    )
                    if had_permission:
                        requestor.user_permissions.add(permission)
                    self.client.force_login(requestor)
                    response = self.client.get(url)
                    self.assertEqual(
                        main.character_name in response_text(response), had_permission
                    )
                    if had_permission:
                        requestor.user_permissions.remove(permission)
                    else:
                        requestor.user_permissions.add(permission)

                    # when
                    response = self.client.get(url)

                    # then
                    self.assertEqual(
                        main.character_name in response_text(response),
                        not had_permission,
                    )

    def test_should_not_return_cached_alliances_without_permission(self):
        # given
        ContactAllianceFactory(contact_set=ContactSetFactory())
        url = reverse("standingsrequests:alliance_standings_data")
        self._load_page_as_user_with_view_permission(url)
        self.client.force_login(UserMainFactory())

        # when
        response = self.client.get(url)

        # then
        self.assertEqual(response.status_code, HTTPStatus.FOUND)

    def _load_page_as_user_with_view_permission(self, url: str):
        user = UserMainFactory(
            permissions__=[
                "standingsrequests.request_standings",
                "standingsrequests.view",
            ]
        )
        self.client.force_login(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
