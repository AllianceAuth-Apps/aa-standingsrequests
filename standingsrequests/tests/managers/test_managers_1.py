from datetime import timedelta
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
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCharacterFactory,
)

from app_utils.testdata_factories import (
    EveCharacterFactory,
    EveCorporationInfoFactory,
    UserFactory,
    UserMainFactory,
)
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingsrequests.constants import CreateCharacterRequestResult
from standingsrequests.helpers.eve_corporation import EveCorporationHelper
from standingsrequests.models import (
    AbstractStandingsRequest,
    Contact,
    ContactLabel,
    ContactSet,
    RequestLogEntry,
    StandingRequest,
    StandingRevocation,
)
from standingsrequests.tests.factories import (
    ContactCharacterFactory,
    ContactCorporationFactory,
    ContactSetFactory,
    EveCorporationHelperFactory,
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StandingRevocationCorporationFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
    make_esi_url,
)
from standingsrequests.tests.utils import TestCaseWithClearCache, extract

APP_CONFIG_PATH = "standingsrequests.core.app_config"
MANAGERS_PATH = "standingsrequests.managers"
MODELS_PATH = "standingsrequests.models"
STANDINGS_API_CHARID = 90_000_123


class TestContactSetManager_CreateNewFromApi(TestCaseWithClearCache):
    @pook.on
    def test_can_create_new_from_api_in_alliance_mode(self):
        # given
        owner_character = EveCharacterFactory(corporation__create_alliance=True)
        UserMainFactory(
            main_character__character=owner_character,
            main_character__scopes=["esi-alliances.read_contacts.v1"],
        )
        label_id = 42
        label_name = "Alpha"
        pook.get(
            make_esi_url(f"alliances/{owner_character.alliance_id}/contacts/labels"),
            reply=HTTPStatus.OK,
            response_headers={"X-Pages": "1"},
            response_json=[
                {
                    "label_id": label_id,
                    "label_name": label_name,
                }
            ],
        )

        character = EveEntityCharacterFactory()
        standing = -5
        pook.get(
            make_esi_url(f"alliances/{owner_character.alliance_id}/contacts"),
            reply=HTTPStatus.OK,
            response_headers={"X-Pages": "1"},
            response_json=[
                {
                    "contact_id": character.id,
                    "contact_type": "character",
                    "label_ids": [label_id],
                    "standing": standing,
                }
            ],
        )

        # when
        with (
            patch(APP_CONFIG_PATH + ".SR_OPERATION_MODE", "alliance"),
            patch(
                APP_CONFIG_PATH + ".STANDINGS_API_CHARID", owner_character.character_id
            ),
        ):
            contact_set: ContactSet = ContactSet.objects.create_new_from_api()

        # then
        self.assertEqual(contact_set.labels.count(), 1)
        label: ContactLabel = contact_set.labels.first()
        self.assertEqual(label.name, label_name)
        self.assertEqual(label.label_id, label_id)

        self.assertEqual(contact_set.contacts.count(), 1)
        contact: Contact = contact_set.contacts.first()
        self.assertEqual(contact.eve_entity, character)
        self.assertEqual(contact.standing, standing)
        self.assertCountEqual(contact.labels.all(), [label])

    @pook.on
    def test_can_create_new_from_api_in_corporation_mode(self):
        # given
        owner_character = EveCharacterFactory()
        UserMainFactory(
            main_character__character=owner_character,
            main_character__scopes=["esi-corporations.read_contacts.v1"],
        )
        label_id = 42
        label_name = "Alpha"
        pook.get(
            make_esi_url(
                f"corporations/{owner_character.corporation_id}/contacts/labels"
            ),
            reply=HTTPStatus.OK,
            response_headers={"X-Pages": "1"},
            response_json=[
                {
                    "label_id": label_id,
                    "label_name": label_name,
                }
            ],
        )

        character = EveEntityCharacterFactory()
        standing = -5
        pook.get(
            make_esi_url(f"corporations/{owner_character.corporation_id}/contacts"),
            reply=HTTPStatus.OK,
            response_headers={"X-Pages": "1"},
            response_json=[
                {
                    "contact_id": character.id,
                    "contact_type": "character",
                    "label_ids": [label_id],
                    "standing": standing,
                }
            ],
        )

        # when
        with (
            patch(APP_CONFIG_PATH + ".SR_OPERATION_MODE", "corporation"),
            patch(
                APP_CONFIG_PATH + ".STANDINGS_API_CHARID",
                owner_character.character_id,
            ),
        ):
            contact_set: ContactSet = ContactSet.objects.create_new_from_api()

        # then
        self.assertEqual(contact_set.labels.count(), 1)
        label: ContactLabel = contact_set.labels.first()
        self.assertEqual(label.name, label_name)
        self.assertEqual(label.label_id, label_id)

        self.assertEqual(contact_set.contacts.count(), 1)
        contact: Contact = contact_set.contacts.first()
        self.assertEqual(contact.eve_entity, character)
        self.assertEqual(contact.standing, standing)
        self.assertCountEqual(contact.labels.all(), [label])

    def test_should_name_owner_character_when_it_has_no_alliance(self):
        # given
        owner_character = EveCharacterFactory(corporation__create_alliance=False)
        UserMainFactory(
            main_character__character=owner_character,
            main_character__scopes=["esi-alliances.read_contacts.v1"],
        )
        existing_contact_set = ContactSetFactory()

        # when
        with (
            patch(APP_CONFIG_PATH + ".SR_OPERATION_MODE", "alliance"),
            patch(
                APP_CONFIG_PATH + ".STANDINGS_API_CHARID", owner_character.character_id
            ),
            patch("esi.openapi_clients.EsiOperation.result") as mock_result,
            patch("esi.openapi_clients.EsiOperation.results") as mock_results,
            self.assertRaises(RuntimeError) as cm,
        ):
            ContactSet.objects.create_new_from_api()

        # then
        self.assertEqual(
            str(cm.exception),
            f"{owner_character.character_name}: "
            "owner character is not a member of an alliance",
        )
        self.assertEqual(ContactSet.objects.get(), existing_contact_set)
        self.assertFalse(mock_result.called)
        self.assertFalse(mock_results.called)


class TestAbstractStandingsRequestManager_PendingRequests(NoSocketsTestCase):
    def test_should_return_zero_when_no_requests(self):
        self.assertEqual(StandingRequest.objects.pending_requests().count(), 0)

    def test_should_return_count_of_pending_requests(self):
        # given
        StandingRequestCharacterFactory()
        StandingRequestCharacterFactory(effective=True)
        StandingRequestCharacterFactory(pending=True)

        # when

        result = StandingRequest.objects.pending_requests()
        # then
        self.assertEqual(result.count(), 2)


@patch(MANAGERS_PATH + ".app_config.SR_OPERATION_MODE", "alliance")
@patch(APP_CONFIG_PATH + ".STANDINGS_API_CHARID", STANDINGS_API_CHARID)
@patch(MANAGERS_PATH + ".notify")
class TestAbstractStandingsRequest_ProcessRequests(NoSocketsTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        owner_character = EveCharacterFactory(character_id=STANDINGS_API_CHARID)
        EveEntityAllianceFactory(id=owner_character.alliance_id)

    def test_when_pilot_standing_satisfied_in_game_mark_effective_and_inform_user(
        self, mock_notify
    ):
        # given
        contact = ContactCharacterFactory(standing=5)
        sr = StandingRequestCharacterFactory(
            contact_id=contact.contact_id, pending=True
        )

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRequest.objects.process_requests()

        # then
        sr.refresh_from_db()
        self.assertTrue(sr.is_effective)
        self.assertIsNotNone(sr.effective_date)
        self.assertEqual(mock_notify.call_count, 1)
        _, kwargs = mock_notify.call_args
        self.assertEqual(kwargs["user"], sr.user)

    def test_when_pilot_standing_satisfied_in_game_mark_effective_and_not_inform_user(
        self, mock_notify
    ):
        # given
        contact = ContactCharacterFactory(standing=5)
        sr = StandingRequestCharacterFactory(
            contact_id=contact.contact_id, pending=True
        )

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", False):
            StandingRequest.objects.process_requests()

        # then
        sr.refresh_from_db()
        self.assertTrue(sr.is_effective)
        self.assertIsNotNone(sr.effective_date)
        self.assertEqual(mock_notify.call_count, 0)

    def test_dont_inform_user_when_sr_was_effective_before(self, mock_notify):
        # given
        contact = ContactCharacterFactory(standing=5)
        StandingRequestCharacterFactory(contact_id=contact.contact_id, effective=True)

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRequest.objects.process_requests()

        # then
        self.assertEqual(mock_notify.call_count, 0)

    def test_when_corporation_standing_satisfied_in_game_mark_effective(
        self, mock_notify
    ):
        contact = ContactCorporationFactory(standing=5)
        sr = StandingRequestCorporationFactory(
            contact_id=contact.contact_id, pending=True
        )

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRequest.objects.process_requests()

        # then
        sr.refresh_from_db()
        self.assertTrue(sr.is_effective)
        self.assertIsNotNone(sr.effective_date)
        self.assertTrue(mock_notify.called)

    def test_notify_about_requests_that_are_reset_and_timed_out(self, mock_notify):
        # given
        contact = ContactCharacterFactory(standing=-5)
        StandingRequestCharacterFactory(
            contact_id=contact.contact_id,
            pending=True,
            action_date=now() - timedelta(hours=25),
        )

        # when
        with (
            patch(MODELS_PATH + ".SR_STANDING_TIMEOUT_HOURS", 24),
            patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True),
        ):
            StandingRequest.objects.process_requests()

        # then
        self.assertEqual(mock_notify.call_count, 2)

    def test_should_notify_manager_and_user_about_timed_out_request(self, mock_notify):
        # given
        contact = ContactCharacterFactory(standing=-5)
        sr = StandingRequestCharacterFactory(
            contact_id=contact.contact_id,
            actioned=True,
            action_date=now() - timedelta(hours=25),
        )
        manager = sr.action_by

        # when
        with (
            patch(MODELS_PATH + ".SR_STANDING_TIMEOUT_HOURS", 24),
            patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True),
        ):
            StandingRequest.objects.process_requests()

        # then
        calls = [call.kwargs for call in mock_notify.call_args_list]
        self.assertEqual([obj["user"] for obj in calls], [manager, sr.user])
        for obj in calls:
            self.assertIsInstance(obj["message"], str)
            self.assertIn(contact.name, obj["message"])
            self.assertIn(sr.user.username, obj["message"])

    def test_should_reset_and_notify_user_only_when_manager_was_deleted(
        self, mock_notify
    ):
        for factory, standing in [
            (StandingRequestCharacterFactory, -5),
            (StandingRevocationCharacterFactory, 5),
        ]:
            with self.subTest(factory=factory.__name__):
                # given
                mock_notify.reset_mock()
                contact = ContactCharacterFactory(standing=standing)
                manager = UserMainApproverFactory()
                user = UserMainRequestorFactory()
                obj = factory(
                    contact_id=contact.contact_id,
                    user=user,
                    action_by=manager,
                    action_date=now() - timedelta(hours=25),
                )
                manager.delete()

                # when
                with (
                    patch(MODELS_PATH + ".SR_STANDING_TIMEOUT_HOURS", 24),
                    patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True),
                ):
                    type(obj).objects.process_requests()

                # then
                obj.refresh_from_db()
                self.assertTrue(obj.is_pending)
                self.assertEqual(
                    [call.kwargs["user"] for call in mock_notify.call_args_list],
                    [user],
                )

    def test_should_reset_all_timed_out_revocations_when_one_has_no_user(
        self, mock_notify
    ):
        # given
        contact_set = ContactSetFactory()
        manager = UserMainApproverFactory()
        user = UserMainRequestorFactory()
        for revocation_user in [None, user]:
            contact = ContactCharacterFactory(contact_set=contact_set, standing=5)
            StandingRevocationCharacterFactory(
                contact_id=contact.contact_id,
                user=revocation_user,
                action_by=manager,
                action_date=now() - timedelta(hours=25),
            )

        # when
        with (
            patch(MODELS_PATH + ".SR_STANDING_TIMEOUT_HOURS", 24),
            patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True),
        ):
            StandingRevocation.objects.process_requests()

        # then
        self.assertEqual(StandingRevocation.objects.pending_requests().count(), 2)
        self.assertEqual(
            [call.kwargs["user"] for call in mock_notify.call_args_list],
            [manager, manager, user],
        )

    def test_dont_notify_about_requests_that_are_reset_and_not_timed_out(
        self, mock_notify
    ):
        # given
        contact = ContactCharacterFactory(standing=-5)
        StandingRequestCharacterFactory(
            contact_id=contact.contact_id,
            actioned=True,
        )

        # when
        with (
            patch(MODELS_PATH + ".SR_STANDING_TIMEOUT_HOURS", 24),
            patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True),
        ):
            StandingRequest.objects.process_requests()

        # then
        self.assertEqual(mock_notify.call_count, 0)

    def test_no_action_when_actioned_standing_but_not_in_game_yet(self, mock_notify):
        # given
        contact = EveEntityCharacterFactory()
        sr = StandingRequestCharacterFactory(
            contact_id=contact.id,
            pending=True,
        )

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRequest.objects.process_requests()

        # then
        sr.refresh_from_db()
        self.assertFalse(sr.is_effective)
        self.assertIsNone(sr.effective_date)
        self.assertEqual(mock_notify.call_count, 0)

    def test_should_notify_user_once_when_revocation_becomes_effective(
        self, mock_notify
    ):
        # given
        contact = ContactCharacterFactory(standing=0)
        sr = StandingRequestCharacterFactory(
            contact_id=contact.contact_id, effective=True
        )
        StandingRevocationCharacterFactory(
            contact_id=contact.contact_id,
            user=sr.user,
            action_by=UserMainApproverFactory(),
            action_date=now(),
        )

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRequest.objects.process_requests()
            StandingRevocation.objects.process_requests()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())
        self.assertEqual(
            [call.kwargs["user"] for call in mock_notify.call_args_list], [sr.user]
        )

    def test_should_notify_current_owner_of_character(self, mock_notify):
        # given
        character = EveCharacterFactory()
        owner = UserMainRequestorFactory()
        add_character_to_user(owner, character)
        ContactCharacterFactory(contact_id=character.character_id, standing=5)
        StandingRequestCharacterFactory(contact_id=character.character_id)

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRequest.objects.process_requests()

        # then
        self.assertEqual(
            [call.kwargs["user"] for call in mock_notify.call_args_list], [owner]
        )

    def test_should_notify_current_owner_about_revocation_without_user(
        self, mock_notify
    ):
        # given
        character = EveCharacterFactory()
        owner = UserMainRequestorFactory()
        add_character_to_user(owner, character)
        ContactCharacterFactory(contact_id=character.character_id, standing=0)
        StandingRevocationCharacterFactory(contact_id=character.character_id, user=None)

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRevocation.objects.process_requests()

        # then
        self.assertEqual(
            [call.kwargs["user"] for call in mock_notify.call_args_list], [owner]
        )

    def test_should_remove_effective_revocation_without_user_or_owner(
        self, mock_notify
    ):
        # given
        contact = ContactCharacterFactory(standing=0)
        StandingRevocationCharacterFactory(
            contact_id=contact.contact_id,
            user=None,
            action_by=UserMainApproverFactory(),
            action_date=now(),
        )

        # when
        with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
            StandingRevocation.objects.process_requests()

        # then
        self.assertFalse(StandingRevocation.objects.exists())
        self.assertFalse(mock_notify.called)

    def test_should_delete_effective_revocation_when_standing_is_back(
        self, mock_notify
    ):
        for factory, contact_factory in [
            (StandingRevocationCharacterFactory, ContactCharacterFactory),
            (StandingRevocationCorporationFactory, ContactCorporationFactory),
        ]:
            with self.subTest(factory=factory.__name__):
                # given
                contact = contact_factory(standing=5)
                factory(contact_id=contact.contact_id, effective=True)

                # when
                with patch(MANAGERS_PATH + ".SR_NOTIFICATIONS_ENABLED", True):
                    StandingRevocation.objects.process_requests()

                # then
                self.assertFalse(StandingRevocation.objects.exists())
                self.assertFalse(mock_notify.called)

    def test_should_process_other_revocations_when_standing_is_back(self, mock_notify):
        # given
        contact_set = ContactSetFactory()
        contact = ContactCharacterFactory(contact_set=contact_set, standing=5)
        StandingRevocationCharacterFactory(
            contact_id=contact.contact_id, effective=True
        )
        other = ContactCharacterFactory(contact_set=contact_set, standing=0)
        StandingRevocationCharacterFactory(contact_id=other.contact_id)

        # when
        StandingRevocation.objects.process_requests()

        # then
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_keep_open_revocation_when_standing_is_back(self, mock_notify):
        # given
        contact = ContactCharacterFactory(standing=5)
        StandingRevocationCharacterFactory(
            contact_id=contact.contact_id, effective=True
        )
        open_revocation = StandingRevocationCharacterFactory(
            contact_id=contact.contact_id
        )

        # when
        StandingRevocation.objects.process_requests()

        # then
        self.assertEqual(StandingRevocation.objects.get(), open_revocation)

    def test_should_add_revocation_when_effective_request_lost_standing(
        self, mock_notify
    ):
        # given
        contact = ContactCharacterFactory(standing=-5)
        StandingRequestCharacterFactory(contact_id=contact.contact_id, effective=True)

        # when
        StandingRequest.objects.process_requests()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, contact.contact_id)
        self.assertEqual(
            revocation.reason, AbstractStandingsRequest.Reason.REVOKED_IN_GAME
        )

    def test_raise_exception_when_called_from_abstract_class(self, mock_notify):
        with self.assertRaises(TypeError):
            AbstractStandingsRequest.objects.process_requests()


class TestAbstractStandingsRequest_UpdateCharacterOwners(NoSocketsTestCase):
    def test_should_ignore_request_deleted_during_the_update(self):
        # given
        requests, owners = [], []
        for _ in range(2):
            character = EveCharacterFactory()
            owner = UserMainRequestorFactory()
            add_character_to_user(owner, character)
            owners.append(owner)
            requests.append(
                StandingRequestCharacterFactory(contact_id=character.character_id)
            )
        # both requests are loaded already when the first one is deleted
        loaded = MagicMock()
        loaded.__iter__.return_value = iter(
            list(StandingRequest.objects.order_by("pk"))
        )
        loaded.values.return_value = [obj.contact_id for obj in requests]
        StandingRequest.objects.get(pk=requests[0].pk).delete()

        # when
        with patch(
            MANAGERS_PATH + ".StandingRequestManager.filter_characters",
            return_value=loaded,
        ):
            StandingRequest.objects.update_character_owners()

        # then
        obj = StandingRequest.objects.get()
        self.assertEqual(obj.pk, requests[1].pk)
        self.assertEqual(obj.user, owners[1])

    def test_should_change_user_only_when_character_has_new_owner(self):
        for factory in [
            StandingRequestCharacterFactory,
            StandingRevocationCharacterFactory,
        ]:
            model = factory._meta.model
            with self.subTest(model=model.__name__):
                # given
                character = EveCharacterFactory()
                owner = UserMainRequestorFactory()
                add_character_to_user(owner, character)
                obj = factory(contact_id=character.character_id, effective=True)
                expected = model.objects.values().get(pk=obj.pk)
                expected["user_id"] = owner.pk

                # when
                model.objects.update_character_owners()

                # then
                self.assertEqual(model.objects.values().get(pk=obj.pk), expected)

    def test_should_keep_state_when_character_has_new_owner(self):
        for state in [{}, {"actioned": True}]:
            with self.subTest(state=state):
                # given
                character = EveCharacterFactory()
                owner = UserMainRequestorFactory()
                add_character_to_user(owner, character)
                sr = StandingRequestCharacterFactory(
                    contact_id=character.character_id, **state
                )
                expected = StandingRequest.objects.values().get(pk=sr.pk)
                expected["user_id"] = owner.pk

                # when
                StandingRequest.objects.update_character_owners()

                # then
                self.assertEqual(
                    StandingRequest.objects.values().get(pk=sr.pk), expected
                )

    def test_should_assign_each_character_to_its_own_owner(self):
        # given
        previous_owner = UserMainRequestorFactory()
        expected = {}
        for _ in range(2):
            character = EveCharacterFactory()
            owner = UserMainRequestorFactory()
            add_character_to_user(owner, character)
            StandingRequestCharacterFactory(
                contact_id=character.character_id, user=previous_owner
            )
            expected[character.character_id] = owner.pk
        unowned = StandingRequestCharacterFactory(user=previous_owner)
        expected[unowned.contact_id] = previous_owner.pk

        # when
        StandingRequest.objects.update_character_owners()

        # then
        self.assertEqual(
            dict(StandingRequest.objects.values_list("contact_id", "user_id")),
            expected,
        )

    def test_should_set_owner_when_revocation_has_no_user(self):
        # given
        character = EveCharacterFactory()
        owner = UserMainRequestorFactory()
        add_character_to_user(owner, character)
        StandingRevocationCharacterFactory(contact_id=character.character_id, user=None)

        # when
        StandingRevocation.objects.update_character_owners()

        # then
        self.assertEqual(StandingRevocation.objects.get().user, owner)

    def test_should_keep_user_when_owner_has_not_changed(self):
        # given
        character = EveCharacterFactory()
        owner = UserMainRequestorFactory()
        add_character_to_user(owner, character)
        StandingRequestCharacterFactory(contact_id=character.character_id, user=owner)

        # when
        StandingRequest.objects.update_character_owners()

        # then
        self.assertEqual(StandingRequest.objects.get().user, owner)

    def test_should_keep_user_when_character_has_no_owner(self):
        # given
        character = EveCharacterFactory()
        sr = StandingRequestCharacterFactory(contact_id=character.character_id)

        # when
        StandingRequest.objects.update_character_owners()

        # then
        self.assertEqual(StandingRequest.objects.get().user, sr.user)

    def test_should_keep_user_of_corporation_request(self):
        # given
        corporation = EveCorporationInfoFactory()
        member = EveCharacterFactory(corporation=corporation)
        add_character_to_user(UserMainRequestorFactory(), member)
        sr = StandingRequestCorporationFactory(contact_id=corporation.corporation_id)

        # when
        StandingRequest.objects.update_character_owners()

        # then
        self.assertEqual(StandingRequest.objects.get().user, sr.user)


class TestAbstractStandingsRequest_PendingRequests(NoSocketsTestCase):
    def test_should_return_true_when_contact_has_pending_request(self):
        sr = StandingRequestCharacterFactory(pending=True)
        got = AbstractStandingsRequest.objects.has_pending_request(sr.contact_id)
        self.assertTrue(got)

    def test_should_return_false_when_contact_has_no_pending_request(self):
        sr = StandingRequestCharacterFactory(effective=True)
        got = AbstractStandingsRequest.objects.has_pending_request(sr.contact_id)
        self.assertFalse(got)


class TestAbstractStandingsRequest_AnnotateIsPending(NoSocketsTestCase):
    def test_pending_request_annotation(self):
        # given
        r1 = StandingRequestCharacterFactory(pending=True)
        r2 = StandingRequestCharacterFactory(effective=True)

        # when
        requests = StandingRequest.objects.all().annotate_is_pending()

        # then
        self.assertTrue(requests.get(pk=r1.pk).is_pending_annotated)
        self.assertFalse(requests.get(pk=r2.pk).is_pending_annotated)


class TestStandingsRequest_ValidateRequests(NoSocketsTestCase):
    def test_should_do_nothing_when_user_has_permission(self):
        # given
        user = UserMainRequestorFactory()
        StandingRequestCharacterFactory(user=user)

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 0)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_create_revocation_when_no_permission(
        self,
    ):
        # given
        user = UserFactory()
        rq = StandingRequestCharacterFactory(user=user, effective=True)

        # when
        StandingRequest.objects.validate_requests()

        # then
        my_revocation = StandingRevocation.objects.get(contact_id=rq.contact_id)
        self.assertEqual(
            my_revocation.reason, StandingRevocation.Reason.LOST_PERMISSION
        )

    @patch(MANAGERS_PATH + ".user_is_missing_corporation_tokens")
    def test_should_create_revocation_when_corporation_is_missing_token(
        self, mock_is_missing_tokens
    ):
        # given
        mock_is_missing_tokens.return_value = True
        user = UserMainRequestorFactory()
        rq = StandingRequestCorporationFactory(user=user, effective=True)

        # when
        StandingRequest.objects.validate_requests()

        # then
        my_revocation = StandingRevocation.objects.get(contact_id=rq.contact_id)
        self.assertEqual(
            my_revocation.reason, StandingRevocation.Reason.MISSING_CORP_TOKEN
        )

    def test_should_create_revocation_when_actioned_and_no_permission(self):
        for factory in [
            StandingRequestCharacterFactory,
            StandingRequestCorporationFactory,
        ]:
            with self.subTest(factory=factory.__name__):
                # given
                sr = factory(user=UserFactory(), actioned=True)

                # when
                StandingRequest.objects.validate_requests()

                # then
                revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
                self.assertEqual(
                    revocation.reason, StandingRevocation.Reason.LOST_PERMISSION
                )
                self.assertTrue(StandingRequest.objects.filter(pk=sr.pk).exists())

    @patch(MANAGERS_PATH + ".user_is_missing_corporation_tokens")
    def test_should_create_revocation_when_actioned_and_corporation_is_missing_token(
        self, mock_is_missing_tokens
    ):
        # given
        mock_is_missing_tokens.return_value = True
        sr = StandingRequestCorporationFactory(actioned=True)

        # when
        StandingRequest.objects.validate_requests()

        # then
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertEqual(
            revocation.reason, StandingRevocation.Reason.MISSING_CORP_TOKEN
        )
        self.assertEqual(StandingRequest.objects.get(), sr)

    def test_should_delete_open_request_when_no_permission(self):
        for factory in [
            StandingRequestCharacterFactory,
            StandingRequestCorporationFactory,
        ]:
            with self.subTest(factory=factory.__name__):
                # given
                sr = factory(user=UserFactory())

                # when
                got = StandingRequest.objects.validate_requests()

                # then
                self.assertEqual(got, 1)
                self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())
                self.assertFalse(StandingRevocation.objects.exists())

    @patch(MANAGERS_PATH + ".user_is_missing_corporation_tokens")
    def test_should_delete_open_request_when_corporation_is_missing_token(
        self, mock_is_missing_tokens
    ):
        # given
        mock_is_missing_tokens.return_value = True
        StandingRequestCorporationFactory()

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 1)
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_create_revocation_when_open_and_has_standing_in_game(self):
        for request_factory, contact_factory in [
            (StandingRequestCharacterFactory, ContactCharacterFactory),
            (StandingRequestCorporationFactory, ContactCorporationFactory),
        ]:
            for standing in [0.1, 5, 10]:
                with self.subTest(factory=request_factory.__name__, standing=standing):
                    # given
                    sr = request_factory(user=UserFactory())
                    contact_factory(contact_id=sr.contact_id, standing=standing)

                    # when
                    StandingRequest.objects.validate_requests()

                    # then
                    revocation = StandingRevocation.objects.get(
                        contact_id=sr.contact_id
                    )
                    self.assertEqual(revocation.contact_type_id, sr.contact_type_id)
                    self.assertEqual(revocation.user, sr.user)
                    self.assertEqual(
                        revocation.reason, StandingRevocation.Reason.LOST_PERMISSION
                    )
                    self.assertTrue(StandingRequest.objects.get(pk=sr.pk).is_pending)

    @patch(MANAGERS_PATH + ".user_is_missing_corporation_tokens")
    def test_should_create_revocation_when_open_and_has_standing_but_missing_token(
        self, mock_is_missing_tokens
    ):
        # given
        mock_is_missing_tokens.return_value = True
        sr = StandingRequestCorporationFactory()
        ContactCorporationFactory(contact_id=sr.contact_id, standing=5)

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 1)
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertEqual(
            revocation.reason, StandingRevocation.Reason.MISSING_CORP_TOKEN
        )
        self.assertTrue(StandingRequest.objects.get().is_pending)

    def test_should_not_add_second_revocation_when_open_and_has_standing(self):
        # given
        sr = StandingRequestCharacterFactory(user=UserFactory())
        ContactCharacterFactory(contact_id=sr.contact_id, standing=5)
        revocation = StandingRevocationCharacterFactory(contact_id=sr.contact_id)

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(StandingRevocation.objects.get(), revocation)
        self.assertEqual(StandingRequest.objects.get(), sr)

    def test_should_not_add_second_revocation_when_standing_was_given(self):
        for params in [{"actioned": True}, {"effective": True}]:
            with self.subTest(params=params):
                # given
                sr = StandingRequestCharacterFactory(user=UserFactory(), **params)
                revocation = StandingRevocationCharacterFactory(
                    contact_id=sr.contact_id
                )

                # when
                StandingRequest.objects.validate_requests()

                # then
                self.assertEqual(
                    StandingRevocation.objects.get(contact_id=sr.contact_id),
                    revocation,
                )

    def test_should_delete_open_request_when_standing_is_not_positive(self):
        for standing in [0, -5, -10]:
            with self.subTest(standing=standing):
                # given
                sr = StandingRequestCharacterFactory(user=UserFactory())
                ContactCharacterFactory(contact_id=sr.contact_id, standing=standing)

                # when
                StandingRequest.objects.validate_requests()

                # then
                self.assertFalse(StandingRequest.objects.exists())
                self.assertFalse(StandingRevocation.objects.exists())

    def test_should_delete_open_request_when_only_other_contact_has_standing(self):
        # given
        StandingRequestCharacterFactory(user=UserFactory())
        ContactCharacterFactory(standing=5)

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_delete_open_request_when_standing_was_removed_in_game(self):
        # given
        sr = StandingRequestCharacterFactory(user=UserFactory())
        ContactCharacterFactory(
            contact_set=ContactSetFactory(date=now() - timedelta(hours=1)),
            contact_id=sr.contact_id,
            standing=5,
        )
        ContactSetFactory()

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_keep_valid_open_request_when_standing_in_game(self):
        # given
        sr = StandingRequestCharacterFactory()
        ContactCharacterFactory(contact_id=sr.contact_id, standing=5)

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 0)
        self.assertTrue(StandingRequest.objects.get(pk=sr.pk).is_pending)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_keep_existing_revocation_when_deleting_open_request(self):
        # given
        sr = StandingRequestCharacterFactory(user=UserFactory())
        revocation = StandingRevocationCharacterFactory(contact_id=sr.contact_id)

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertEqual(StandingRevocation.objects.get(), revocation)

    def test_should_only_affect_invalid_requests(self):
        # given
        valid = [
            StandingRequestCharacterFactory(**params)
            for params in ({}, {"actioned": True}, {"effective": True})
        ]
        invalid_user = UserFactory()
        StandingRequestCharacterFactory(user=invalid_user)
        effective = StandingRequestCharacterFactory(user=invalid_user, effective=True)

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 2)
        self.assertCountEqual(StandingRequest.objects.all(), [*valid, effective])
        self.assertEqual(
            StandingRevocation.objects.get().contact_id, effective.contact_id
        )

    def test_should_not_create_revocation_when_new_owner_has_permission(self):
        # given
        character = EveCharacterFactory()
        add_character_to_user(UserMainRequestorFactory(), character)
        StandingRequestCharacterFactory(
            contact_id=character.character_id, user=UserFactory(), effective=True
        )

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_create_revocation_when_new_owner_has_no_permission(self):
        # given
        character = EveCharacterFactory()
        owner = UserMainFactory()
        add_character_to_user(owner, character)
        StandingRequestCharacterFactory(
            contact_id=character.character_id, effective=True
        )

        # when
        StandingRequest.objects.validate_requests()

        # then
        revocation = StandingRevocation.objects.get(contact_id=character.character_id)
        self.assertEqual(revocation.user, owner)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_not_add_second_revocation_when_no_permission(self):
        for state in ["pending", "actioned"]:
            with self.subTest(state=state):
                # given
                sr = StandingRequestCharacterFactory(user=UserFactory(), effective=True)
                revocation = StandingRevocationCharacterFactory(
                    contact_id=sr.contact_id,
                    action_date=now() if state == "actioned" else None,
                )

                # when
                StandingRequest.objects.validate_requests()

                # then
                self.assertEqual(
                    StandingRevocation.objects.get(contact_id=sr.contact_id),
                    revocation,
                )

    @patch(MANAGERS_PATH + ".user_is_missing_corporation_tokens")
    def test_should_not_add_second_revocation_when_corporation_is_missing_token(
        self, mock_is_missing_tokens
    ):
        # given
        mock_is_missing_tokens.return_value = True
        sr = StandingRequestCorporationFactory(effective=True)
        revocation = StandingRevocationCorporationFactory(
            contact_id=sr.contact_id, action_date=now()
        )

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(StandingRevocation.objects.get(), revocation)

    @patch(MANAGERS_PATH + ".user_is_missing_corporation_tokens")
    def test_keep_corp_standing_request_when_all_token_recorded(
        self, mock_is_missing_tokens
    ):
        # given
        mock_is_missing_tokens.return_value = False
        user = UserMainRequestorFactory()
        StandingRequestCorporationFactory(user=user)

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertFalse(StandingRevocation.objects.exists())


@patch(MANAGERS_PATH + ".user_is_missing_corporation_tokens")
class TestStandingsRequest_ValidateRequests_ChangedDuringRun(NoSocketsTestCase):
    """Requests are changed while the tokens of a corporation are checked."""

    def test_should_create_revocation_when_no_longer_open(self, mock_is_missing_tokens):
        for changes in [
            {"action_date": now()},
            {"action_date": now(), "is_effective": True},
            {"is_effective": True},
        ]:
            with self.subTest(changes=changes):
                # given
                sr = StandingRequestCorporationFactory()
                request = StandingRequest.objects.filter(pk=sr.pk)

                def change_request(request=request, changes=changes, **kwargs):
                    request.update(**changes)
                    return True

                mock_is_missing_tokens.side_effect = change_request

                # when
                got = StandingRequest.objects.validate_requests()

                # then
                self.assertEqual(got, 1)
                self.assertTrue(request.filter(**changes).exists())
                revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
                self.assertEqual(
                    revocation.reason, StandingRevocation.Reason.MISSING_CORP_TOKEN
                )
                request.delete()

    def test_should_delete_request_when_open_again(self, mock_is_missing_tokens):
        # given
        StandingRequestCorporationFactory(actioned=True)

        def reset_request(**kwargs):
            StandingRequest.objects.update(action_by=None, action_date=None)
            return True

        mock_is_missing_tokens.side_effect = reset_request

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 1)
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_skip_deleted_request(self, mock_is_missing_tokens):
        for params in [{}, {"actioned": True}, {"effective": True}]:
            with self.subTest(params=params):
                # given
                StandingRequestCorporationFactory(**params)

                def delete_request(**kwargs):
                    StandingRequest.objects.all().delete()
                    return True

                mock_is_missing_tokens.side_effect = delete_request

                # when
                got = StandingRequest.objects.validate_requests()

                # then
                self.assertEqual(got, 0)
                self.assertFalse(StandingRequest.objects.exists())
                self.assertFalse(StandingRevocation.objects.exists())

    def test_should_create_revocation_when_later_request_was_confirmed(
        self, mock_is_missing_tokens
    ):
        # given
        corporation_request = StandingRequestCorporationFactory()
        sr = StandingRequestCharacterFactory(user=UserFactory())

        def confirm_later_request(**kwargs):
            StandingRequest.objects.filter(pk=sr.pk).update(action_date=now())
            return False

        mock_is_missing_tokens.side_effect = confirm_later_request

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 1)
        self.assertCountEqual(StandingRequest.objects.all(), [corporation_request, sr])
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_skip_request_when_owner_has_changed(self, mock_is_missing_tokens):
        for params in [{}, {"actioned": True}, {"effective": True}]:
            with self.subTest(params=params):
                # given
                corporation = StandingRequestCorporationFactory()
                sr = StandingRequestCharacterFactory(user=UserFactory(), **params)
                new_owner = UserMainRequestorFactory()

                def change_owner(sr=sr, new_owner=new_owner, **kwargs):
                    StandingRequest.objects.filter(pk=sr.pk).update(user=new_owner)
                    return False

                mock_is_missing_tokens.side_effect = change_owner

                # when
                got = StandingRequest.objects.validate_requests()

                # then
                self.assertEqual(got, 0)
                self.assertEqual(StandingRequest.objects.get(pk=sr.pk).user, new_owner)
                self.assertFalse(StandingRevocation.objects.exists())
                corporation.delete()

    def test_should_continue_after_deleted_request(self, mock_is_missing_tokens):
        # given
        deleted = StandingRequestCorporationFactory(effective=True)
        sr = StandingRequestCharacterFactory(user=UserFactory(), effective=True)

        def delete_first_request(**kwargs):
            StandingRequest.objects.filter(pk=deleted.pk).delete()
            return True

        mock_is_missing_tokens.side_effect = delete_first_request

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 1)
        self.assertEqual(StandingRequest.objects.get(), sr)
        self.assertEqual(StandingRevocation.objects.get().contact_id, sr.contact_id)

    def test_should_keep_valid_request_when_confirmed(self, mock_is_missing_tokens):
        # given
        sr = StandingRequestCorporationFactory()

        def confirm_request(**kwargs):
            StandingRequest.objects.update(action_date=now())
            return False

        mock_is_missing_tokens.side_effect = confirm_request

        # when
        got = StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(got, 0)
        self.assertTrue(StandingRequest.objects.get(pk=sr.pk).is_actioned)
        self.assertFalse(StandingRevocation.objects.exists())


class TestStandingsRequest_ValidateRequests_EsiProblems(TestCaseWithClearCache):
    def setUp(self):
        cache.clear()
        # user does not own any member of the corporation
        self.sr = StandingRequestCorporationFactory(effective=True)

    @staticmethod
    def _make_esi_corporation(alliance_id: int | None = None) -> SimpleNamespace:
        """Return a corporation with one member as returned by the ESI client."""
        return SimpleNamespace(
            alliance_id=alliance_id,
            ceo_id=90000001,
            member_count=1,
            name="corporation",
            ticker="CORP",
        )

    def _give_user_all_tokens(self):
        corporation = EveCorporationInfoFactory(corporation_id=self.sr.contact_id)
        add_character_to_user(
            self.sr.user,
            EveCharacterFactory(corporation=corporation),
            scopes=["required_scope"],
        )

    def _validate_requests(self, **esi_result) -> int:
        with patch("esi.openapi_clients.EsiOperation.result", **esi_result):
            return StandingRequest.objects.validate_requests()

    def test_should_keep_corporation_when_esi_has_problems(self):
        cases = {
            "server error": HTTPServerError(503, {}, None),
            "error limit": ESIErrorLimitException(reset=10),
            "bucket limit": ESIBucketLimitException(bucket=MagicMock(), reset=10),
        }
        for name, ex in cases.items():
            with self.subTest(name):
                # when
                got = self._validate_requests(side_effect=ex)

                # then
                self.assertEqual(got, 0)
                self.assertFalse(StandingRevocation.objects.exists())
                self.assertTrue(StandingRequest.objects.filter(pk=self.sr.pk).exists())

    def test_should_keep_open_request_when_esi_has_problems(self):
        # given
        StandingRequest.objects.update(
            action_by=None, action_date=None, is_effective=False
        )

        # when
        got = self._validate_requests(side_effect=HTTPServerError(503, {}, None))

        # then
        self.assertEqual(got, 0)
        self.assertEqual(StandingRequest.objects.get(), self.sr)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_still_validate_other_requests(self):
        # given
        other = StandingRequestCharacterFactory(user=UserFactory(), effective=True)

        # when
        got = self._validate_requests(side_effect=ESIErrorLimitException(reset=10))

        # then
        self.assertEqual(got, 1)
        self.assertEqual(StandingRevocation.objects.get().contact_id, other.contact_id)

    def test_should_revoke_corporation_when_user_lost_permission(self):
        # given
        StandingRequest.objects.update(user=UserFactory())

        # when
        self._validate_requests(side_effect=HTTPServerError(503, {}, None))

        # then
        revocation = StandingRevocation.objects.get(contact_id=self.sr.contact_id)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_revoke_corporation_when_esi_is_available_again(self):
        # given
        self._validate_requests(side_effect=HTTPServerError(503, {}, None))

        # when
        self._validate_requests(return_value=self._make_esi_corporation())

        # then
        revocation = StandingRevocation.objects.get(contact_id=self.sr.contact_id)
        self.assertEqual(
            revocation.reason, StandingRevocation.Reason.MISSING_CORP_TOKEN
        )

    def test_should_keep_corporation_in_all_states(self):
        # given
        StandingRequest.objects.all().delete()
        StandingRequestCorporationFactory()  # pending
        StandingRequestCorporationFactory(actioned=True)
        StandingRequestCorporationFactory(effective=True)
        before = list(StandingRequest.objects.order_by("pk").values())

        # when
        got = self._validate_requests(side_effect=HTTPServerError(503, {}, None))

        # then
        self.assertEqual(got, 0)
        self.assertEqual(list(StandingRequest.objects.order_by("pk").values()), before)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_keep_corporation_when_alliance_name_can_not_be_resolved(self):
        # when
        with patch(
            "standingsrequests.helpers.eve_corporation.EveEntity.objects.resolve_name",
            side_effect=HTTPServerError(503, {}, None),
        ):
            got = self._validate_requests(
                return_value=self._make_esi_corporation(alliance_id=99000001)
            )

        # then
        self.assertEqual(got, 0)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_cached_corporation_when_esi_has_problems(self):
        # given
        cached = EveCorporationHelperFactory(
            corporation_id=self.sr.contact_id, member_count=1
        )
        cache.set(EveCorporationHelper._get_cache_key(self.sr.contact_id), cached)

        # when
        got = self._validate_requests(side_effect=HTTPServerError(503, {}, None))

        # then
        self.assertEqual(got, 1)
        revocation = StandingRevocation.objects.get(contact_id=self.sr.contact_id)
        self.assertEqual(
            revocation.reason, StandingRevocation.Reason.MISSING_CORP_TOKEN
        )

    def test_should_revoke_only_corporations_which_can_be_checked(self):
        # given
        other = StandingRequestCorporationFactory(effective=True)

        def result(operation, **_kwargs):
            if operation._kwargs["corporation_id"] == other.contact_id:
                return self._make_esi_corporation()
            raise HTTPServerError(503, {}, None)

        # when
        got = self._validate_requests(new=result)

        # then
        self.assertEqual(got, 1)
        self.assertEqual(StandingRevocation.objects.get().contact_id, other.contact_id)

    @patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": ["required_scope"]})
    def test_should_keep_corporation_when_sso_is_not_available(self):
        # given
        self._give_user_all_tokens()
        Token.objects.update(created=now() - timedelta(days=1))

        # when
        with patch.object(Token, "refresh", side_effect=IncompleteResponseError):
            got = self._validate_requests(return_value=self._make_esi_corporation())

        # then
        self.assertEqual(got, 0)
        self.assertFalse(StandingRevocation.objects.exists())

    @patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": ["required_scope"]})
    def test_should_revoke_corporation_when_token_was_rejected(self):
        # given
        self._give_user_all_tokens()
        Token.objects.update(created=now() - timedelta(days=1))

        # when
        with patch.object(Token, "refresh", side_effect=TokenInvalidError):
            got = self._validate_requests(return_value=self._make_esi_corporation())

        # then
        self.assertEqual(got, 1)
        revocation = StandingRevocation.objects.get(contact_id=self.sr.contact_id)
        self.assertEqual(
            revocation.reason, StandingRevocation.Reason.MISSING_CORP_TOKEN
        )

    @patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": ["required_scope"]})
    def test_should_keep_corporation_with_all_tokens_when_esi_is_available_again(self):
        # given
        self._give_user_all_tokens()
        self._validate_requests(side_effect=HTTPServerError(503, {}, None))

        # when
        got = self._validate_requests(return_value=self._make_esi_corporation())

        # then
        self.assertEqual(got, 0)
        self.assertFalse(StandingRevocation.objects.exists())


@patch(MANAGERS_PATH + ".create_eve_entities", MagicMock())
@patch(APP_CONFIG_PATH + ".SR_REQUIRED_SCOPES", {"Guest": ["required_scope"]})
class TestStandingsRequestManager_CreateCharacterRequest(NoSocketsTestCase):
    def test_should_create_pending_request_when_contact_has_no_standing(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(user, character, scopes=["required_scope"])

        # when
        result: CreateCharacterRequestResult = (
            StandingRequest.objects.create_character_request(
                user=user, character=character
            )
        )

        # then
        self.assertEqual(result, CreateCharacterRequestResult.NO_ERROR)
        self.assertEqual(StandingRequest.objects.count(), 1)
        sr: StandingRequest = StandingRequest.objects.first()
        self.assertEqual(sr.contact_id, character.character_id)
        self.assertTrue(sr.is_pending)

    def test_should_create_auto_confirm_request_when_contact_has_standing(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        ContactCharacterFactory(contact_id=character.character_id, standing=5)
        add_character_to_user(user, character, scopes=["required_scope"])

        # when
        result: CreateCharacterRequestResult = (
            StandingRequest.objects.create_character_request(
                user=user, character=character
            )
        )

        # then
        self.assertEqual(result, CreateCharacterRequestResult.NO_ERROR)
        self.assertEqual(StandingRequest.objects.count(), 1)
        sr: StandingRequest = StandingRequest.objects.first()
        self.assertEqual(sr.contact_id, character.character_id)
        self.assertTrue(sr.is_effective)
        self.assertEqual(
            RequestLogEntry.objects.filter(
                action_by__isnull=True,
                requested_for__character_id=character.character_id,
                requested_by__user=user,
                request_type=RequestLogEntry.RequestType.REQUEST,
                action=RequestLogEntry.Action.CONFIRMED,
                reason=StandingRequest.Reason.STANDING_IN_GAME,
            ).count(),
            1,
        )

    def test_should_not_create_request_when_character_already_has_pending_request(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(user, character, scopes=["required_scope"])
        sr = StandingRequestCharacterFactory(contact_id=character.character_id)

        # when
        result: CreateCharacterRequestResult = (
            StandingRequest.objects.create_character_request(
                user=user, character=character
            )
        )

        # then
        self.assertEqual(result, CreateCharacterRequestResult.CHARACTER_HAS_REQUEST)
        self.assertSetEqual(extract(StandingRequest.objects, "pk"), {sr.pk})

    def test_should_not_create_request_when_character_already_has_pending_revocation(
        self,
    ):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(user, character, scopes=["required_scope"])
        StandingRevocationCharacterFactory(contact_id=character.character_id)

        # when
        result: CreateCharacterRequestResult = (
            StandingRequest.objects.create_character_request(
                user=user, character=character
            )
        )

        # then
        self.assertEqual(result, CreateCharacterRequestResult.CHARACTER_HAS_REQUEST)
        self.assertEqual(StandingRequest.objects.count(), 0)

    def test_should_not_create_new_request_when_character_is_missing_scopes(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(user, character, scopes=["invalid_scope"])

        # when
        result: CreateCharacterRequestResult = (
            StandingRequest.objects.create_character_request(
                user=user, character=character
            )
        )

        # then
        self.assertEqual(
            result, CreateCharacterRequestResult.CHARACTER_IS_MISSING_SCOPES
        )
        self.assertEqual(StandingRequest.objects.count(), 0)

    def test_should_not_create_new_request_when_another_user_owns_character(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(
            UserMainRequestorFactory(), character, scopes=["required_scope"]
        )

        # when
        result: CreateCharacterRequestResult = (
            StandingRequest.objects.create_character_request(
                user=user, character=character
            )
        )

        # then
        self.assertEqual(result, CreateCharacterRequestResult.USER_IS_NOT_OWNER)
        self.assertEqual(StandingRequest.objects.count(), 0)

    def test_should_not_create_new_request_when_character_is_orphan(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()

        # when
        result: CreateCharacterRequestResult = (
            StandingRequest.objects.create_character_request(
                user=user, character=character
            )
        )

        # then
        self.assertEqual(result, CreateCharacterRequestResult.USER_IS_NOT_OWNER)
        self.assertEqual(StandingRequest.objects.count(), 0)


class TestStandingsRequestManager_CreateCorporationRequest(NoSocketsTestCase):
    def test_should_create_request(self):
        # given
        user = UserMainRequestorFactory()
        corporation = EveCorporationInfoFactory()

        # when
        with patch(MANAGERS_PATH + ".user_can_request_corporation_standing") as m:
            m.return_value = True
            got = StandingRequest.objects.create_corporation_request(
                user=user, corporation_id=corporation.corporation_id
            )

        # then
        self.assertTrue(got)
        self.assertEqual(StandingRequest.objects.count(), 1)
        sr: StandingRequest = StandingRequest.objects.first()
        self.assertEqual(sr.contact_id, corporation.corporation_id)
        self.assertTrue(sr.is_pending)

    def test_should_not_create_request_when_user_is_missing_tokens(self):
        # given
        user = UserMainRequestorFactory()
        corporation = EveCorporationInfoFactory()

        # when
        with patch(MANAGERS_PATH + ".user_can_request_corporation_standing") as m:
            m.return_value = False
            got = StandingRequest.objects.create_corporation_request(
                user=user, corporation_id=corporation.corporation_id
            )

        # then
        self.assertFalse(got)
        self.assertEqual(StandingRequest.objects.count(), 0)

    def test_should_not_create_request_when_contact_already_has_pending_request(self):
        # given
        user = UserMainRequestorFactory()
        corporation = EveCorporationInfoFactory()
        sr = StandingRequestCorporationFactory(contact_id=corporation.corporation_id)

        # when
        with patch(MANAGERS_PATH + ".user_can_request_corporation_standing") as m:
            m.return_value = True
            got = StandingRequest.objects.create_corporation_request(
                user=user, corporation_id=corporation.corporation_id
            )

        # then
        self.assertFalse(got)
        self.assertSetEqual(extract(StandingRequest.objects, "pk"), {sr.pk})

    def test_should_not_create_request_when_contact_already_has_revocation(self):
        # given
        user = UserMainRequestorFactory()
        corporation = EveCorporationInfoFactory()
        StandingRevocationCorporationFactory(contact_id=corporation.corporation_id)

        # when
        with patch(MANAGERS_PATH + ".user_can_request_corporation_standing") as m:
            m.return_value = True
            got = StandingRequest.objects.create_corporation_request(
                user=user, corporation_id=corporation.corporation_id
            )

        # then
        self.assertFalse(got)
        self.assertEqual(StandingRequest.objects.count(), 0)


class TestStandingsRequestManager_GetOrCreate2(NoSocketsTestCase):
    def test_should_create_new_request_when_none_exists(self):
        # when
        user = UserMainRequestorFactory()
        contact = ContactCharacterFactory()

        # when
        obj: StandingRequest
        obj = StandingRequest.objects.get_or_create_2(
            user, contact.contact_id, StandingRequest.ContactType.CHARACTER
        )

        # then
        self.assertEqual(obj.contact_id, contact.contact_id)

    def test_should_return_existing_request(self):
        # when
        user = UserMainRequestorFactory()
        contact = ContactCharacterFactory()
        obj_1 = StandingRequestCharacterFactory(contact_id=contact.contact_id)

        # when
        obj_2: StandingRequest
        obj_2 = StandingRequest.objects.get_or_create_2(
            user, contact.contact_id, StandingRequest.ContactType.CHARACTER
        )

        # then
        self.assertEqual(StandingRequest.objects.count(), 1)
        self.assertEqual(obj_2, obj_1)


class TestStandingsRevocationManager_AddRevocation(NoSocketsTestCase):
    def test_can_create_minimal(self):
        # given
        contact_id = 90_000_123

        # when
        got: StandingRevocation = StandingRevocation.objects.add_revocation(
            contact_id=contact_id,
            contact_type=StandingRevocation.ContactType.CHARACTER,
        )

        # then
        self.assertEqual(got.contact_id, contact_id)
        self.assertIsNone(got.user)
        self.assertEqual(got.reason, StandingRevocation.Reason.NONE)

    def test_can_create_full(self):
        # given
        contact_id = 90_000_123
        user = UserMainApproverFactory()
        reason = StandingRevocation.Reason.REVOKED_IN_GAME

        # when
        got: StandingRevocation = StandingRevocation.objects.add_revocation(
            contact_id=contact_id,
            contact_type=StandingRevocation.ContactType.CHARACTER,
            user=user,
            reason=reason,
        )

        # then
        self.assertEqual(got.contact_id, contact_id)
        self.assertEqual(got.user, user)
        self.assertEqual(got.reason, reason)

    def test_should_return_none_when_revocation_already(self):
        # given
        contact_id = 90_000_123
        StandingRevocationCharacterFactory(contact_id=contact_id)

        # when
        got = StandingRevocation.objects.add_revocation(
            contact_id, StandingRevocation.ContactType.CHARACTER
        )

        # then
        self.assertIsNone(got)

    def test_should_return_none_when_revocation_is_actioned(self):
        # given
        revocation = StandingRevocationCharacterFactory(action_date=now())

        # when
        got = StandingRevocation.objects.add_revocation(
            revocation.contact_id, StandingRevocation.ContactType.CHARACTER
        )

        # then
        self.assertIsNone(got)
        self.assertEqual(StandingRevocation.objects.get(), revocation)

    def test_should_add_revocation_when_existing_one_is_effective(self):
        # given
        revocation = StandingRevocationCharacterFactory(effective=True)

        # when
        got = StandingRevocation.objects.add_revocation(
            revocation.contact_id, StandingRevocation.ContactType.CHARACTER
        )

        # then
        self.assertTrue(got.is_pending)
        self.assertEqual(got.contact_id, revocation.contact_id)

    def test_should_add_revocation_when_other_contact_has_one(self):
        # given
        StandingRevocationCharacterFactory(contact_id=90_000_001)
        StandingRevocationCharacterFactory(contact_id=90_000_002, action_date=now())

        # when
        got = StandingRevocation.objects.add_revocation(
            90_000_003, StandingRevocation.ContactType.CHARACTER
        )

        # then
        self.assertEqual(got.contact_id, 90_000_003)
