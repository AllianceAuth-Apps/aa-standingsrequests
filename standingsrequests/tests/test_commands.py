from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils.timezone import now
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCharacterFactory,
    EveEntityCorporationFactory,
)

from app_utils.testdata_factories import EveCharacterFactory
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingsrequests.models import StandingRequest
from standingsrequests.tests.factories import (
    ContactCharacterFactory,
    ContactSetFactory,
    UserMainRequestorFactory,
)

PACKAGE_PATH = "standingsrequests.management.commands"
TEST_REQUIRED_SCOPE = "mind_reading.v1"
STANDINGS_ALLIANCE_ID = 99_000_123
APP_CONFIG_PATH = "standingsrequests.core.app_config"


@override_settings(CELERY_ALWAYS_EAGER=True, CELERY_EAGER_PROPAGATES_EXCEPTIONS=True)
@patch(
    APP_CONFIG_PATH + ".STR_ALLIANCE_IDS",
    [str(STANDINGS_ALLIANCE_ID)],
)
@patch(
    APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES",
    {"Member": [TEST_REQUIRED_SCOPE], "Blue": [], "": []},
)
@patch(PACKAGE_PATH + ".standingsrequests_sync_blue_alts.get_input")
class TestSyncRequests(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        EveCharacterFactory(alliance_id=STANDINGS_ALLIANCE_ID)
        cls.main_character = EveCharacterFactory(alliance_id=STANDINGS_ALLIANCE_ID)
        EveEntityAllianceFactory(id=cls.main_character.alliance_id)
        EveEntityCharacterFactory(id=cls.main_character.character_id)
        EveEntityCorporationFactory(id=cls.main_character.corporation_id)

    def test_abort_if_input_is_not_y(self, mock_get_input):
        mock_get_input.return_value = "N"

        # when
        call_command("standingsrequests_sync_blue_alts", stdout=StringIO())

        # then
        self.assertEqual(StandingRequest.objects.count(), 0)

    def test_should_stop_when_no_contacts_are_loaded(self, mock_get_input):
        # given
        mock_get_input.return_value = "Y"

        # when
        with self.assertRaisesMessage(CommandError, "No contacts have been loaded"):
            call_command("standingsrequests_sync_blue_alts", stdout=StringIO())

        # then
        self.assertFalse(StandingRequest.objects.exists())

    def test_creates_new_request_for_blue_alt(self, mock_get_input):
        # given
        mock_get_input.return_value = "Y"
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory()
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(contact_set=cs, contact_id=alt.character_id, standing=5)

        # when
        call_command("standingsrequests_sync_blue_alts", stdout=StringIO())

        # then
        self.assertEqual(StandingRequest.objects.count(), 1)
        request = StandingRequest.objects.first()
        self.assertEqual(request.user, user)
        self.assertEqual(request.contact_id, alt.character_id)
        self.assertEqual(request.is_effective, True)
        self.assertAlmostEqual((now() - request.request_date).seconds, 0, delta=30)
        self.assertAlmostEqual((now() - request.action_date).seconds, 0, delta=30)
        self.assertAlmostEqual((now() - request.effective_date).seconds, 0, delta=30)
