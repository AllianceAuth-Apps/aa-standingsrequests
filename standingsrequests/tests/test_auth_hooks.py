from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import DatabaseError
from django.utils.timezone import now
from esi.models import Token

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.tests.auth_utils import AuthUtils
from app_utils.testdata_factories import EveCharacterFactory, UserMainFactory
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingsrequests.auth_hooks import StandingsRequestService
from standingsrequests.models import StandingRequest, StandingRevocation
from standingsrequests.tests.factories import (
    ContactCharacterFactory,
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StateFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
)


class TestStandingsRequestService(NoSocketsTestCase):
    def test_should_revoke_effective_standing_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertEqual(revocation.user, user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_revoke_actioned_standing_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        sr = StandingRequestCharacterFactory(user=user, actioned=True)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertEqual(revocation.user, user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_revoke_automatically_confirmed_standing_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True, action_by=None)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertEqual(revocation.user, user)

    def test_should_revoke_all_standings_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        character = StandingRequestCharacterFactory(user=user, effective=True)
        corporation = StandingRequestCorporationFactory(user=user, effective=True)
        StandingRequestCharacterFactory(user=user)  # pending

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertCountEqual(
            StandingRevocation.objects.values_list("contact_id", "contact_type_id"),
            [
                (character.contact_id, character.contact_type_id),
                (corporation.contact_id, corporation.contact_type_id),
            ],
        )

    def test_should_not_add_second_revocation_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)
        revocation = StandingRevocationCharacterFactory(
            user=user, contact_id=sr.contact_id
        )

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertEqual(StandingRevocation.objects.get(), revocation)

    def test_should_keep_requests_of_other_users(self):
        # given
        user = UserMainFactory()
        StandingRequestCharacterFactory(user=user, effective=True)
        other = StandingRequestCharacterFactory(effective=True)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertEqual(StandingRequest.objects.get(), other)
        self.assertFalse(
            StandingRevocation.objects.filter(contact_id=other.contact_id).exists()
        )

    def test_should_revoke_outdated_request_when_previous_owner_lost_access(self):
        # given
        user = UserMainFactory()
        character = EveCharacterFactory()
        add_character_to_user(UserMainRequestorFactory(), character)
        StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, character.character_id)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_keep_request_when_previous_owner_is_deleted_after_update(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        owner = UserMainRequestorFactory()
        add_character_to_user(owner, character)
        StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )
        StandingRequest.objects.update_character_owners()

        # when
        user.delete()

        # then
        self.assertEqual(StandingRequest.objects.get().user, owner)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_outdated_request_when_previous_owner_is_deleted(self):
        # given
        user = UserMainRequestorFactory()
        character = EveCharacterFactory()
        add_character_to_user(UserMainRequestorFactory(), character)
        StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )

        # when
        user.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, character.character_id)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_delete_pending_request_only_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        StandingRequestCharacterFactory(user=user)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_open_request_with_standing_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        sr = StandingRequestCharacterFactory(user=user)
        ContactCharacterFactory(contact_id=sr.contact_id, standing=5)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertEqual(revocation.user, user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_do_nothing_when_user_without_requests_lost_access(self):
        # given
        user = UserMainFactory()
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertEqual(StandingRequest.objects.get(), sr)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_do_nothing_when_user_without_requests_is_deleted(self):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        user.delete()

        # then
        self.assertEqual(StandingRequest.objects.get(), sr)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_keep_requests_when_user_has_access(self):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertTrue(StandingRequest.objects.filter(pk=sr.pk).exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_effective_standing_when_user_is_deleted(self):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)

        # when
        user.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertIsNone(revocation.user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_not_revoke_pending_request_when_user_is_deleted(self):
        # given
        user = UserMainRequestorFactory()
        StandingRequestCharacterFactory(user=user)

        # when
        user.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_open_request_with_standing_when_user_is_deleted(self):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user)
        ContactCharacterFactory(contact_id=sr.contact_id, standing=5)

        # when
        user.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertIsNone(revocation.user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_keep_request_when_user_lost_main_character(self):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)
        user.profile.main_character = None

        # when
        user.profile.save()

        # then
        self.assertEqual(StandingRequest.objects.get(), sr)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_effective_standing_when_permission_is_removed(self):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)

        # when
        with self.captureOnCommitCallbacks(execute=True):
            user.user_permissions.clear()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertEqual(revocation.user, user)


class TestStandingsRequestServiceMainCharacterMoves(NoSocketsTestCase):
    """Auth removes the main of the previous owner before storing the new owner."""

    @staticmethod
    def _create_user_with_access_through_state() -> User:
        user = UserMainFactory()
        permission = AuthUtils.get_permission_by_name(
            StandingRequest.REQUEST_PERMISSION_NAME
        )
        StateFactory(
            permissions=[permission.pk],
            member_characters=[user.profile.main_character],
        )
        return User.objects.get(pk=user.pk)  # clears the permission cache

    @staticmethod
    def _move_character(character, new_owner):
        ownership = CharacterOwnership.objects.get(character=character)
        Token.objects.create(
            user=new_owner,
            character_id=character.character_id,
            character_name=character.character_name,
            character_owner_hash=ownership.owner_hash,
        )

    def test_should_keep_standing_when_main_moves_to_other_user(self):
        # given
        user = UserMainRequestorFactory()
        character = user.profile.main_character
        new_owner = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )

        # when
        self._move_character(character, new_owner)

        # then
        self.assertEqual(character.character_ownership.user, new_owner)
        self.assertEqual(StandingRequest.objects.get(), sr)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_keep_standing_when_access_through_state_is_lost_with_main(self):
        # given
        user = self._create_user_with_access_through_state()
        character = user.profile.main_character
        new_owner = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )

        # when
        self._move_character(character, new_owner)

        # then
        user = User.objects.get(pk=user.pk)
        self.assertFalse(user.has_perm(StandingRequest.REQUEST_PERMISSION_NAME))
        self.assertEqual(StandingRequest.objects.get(), sr)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_assign_request_to_new_owner_when_validating_after_move(self):
        # given
        user = self._create_user_with_access_through_state()
        character = user.profile.main_character
        new_owner = UserMainRequestorFactory()
        StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )
        self._move_character(character, new_owner)

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertEqual(StandingRequest.objects.get().user, new_owner)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_standing_when_validating_after_main_was_lost(self):
        # given
        user = self._create_user_with_access_through_state()
        character = user.profile.main_character
        StandingRequestCharacterFactory(
            user=user, contact_id=character.character_id, effective=True
        )
        CharacterOwnership.objects.get(character=character).delete()
        self.assertFalse(StandingRevocation.objects.exists())

        # when
        StandingRequest.objects.validate_requests()

        # then
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, character.character_id)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

    def test_should_delete_open_request_when_validating_after_main_was_lost(self):
        # given
        user = self._create_user_with_access_through_state()
        character = user.profile.main_character
        StandingRequestCharacterFactory(user=user, contact_id=character.character_id)
        CharacterOwnership.objects.get(character=character).delete()
        self.assertTrue(StandingRequest.objects.exists())

        # when
        StandingRequest.objects.validate_requests()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_revoke_standing_when_user_without_main_is_deleted(self):
        # given
        user = UserMainRequestorFactory()
        user.profile.main_character = None
        user.profile.save()
        sr = StandingRequestCharacterFactory(user=user, effective=True)

        # when
        user.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertIsNone(revocation.user)

    def test_should_revoke_standing_when_user_without_access_is_deleted(self):
        # given
        user = UserMainFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)

        # when
        user.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.contact_id, sr.contact_id)
        self.assertIsNone(revocation.user)


class TestUpdateRequestsWhenOwnerChanged(NoSocketsTestCase):
    def setUp(self):
        self.previous_owner = UserMainRequestorFactory()
        self.new_owner = UserMainRequestorFactory()
        self.character = self._create_character_without_owner()

    def _create_character_without_owner(self):
        character = EveCharacterFactory()
        add_character_to_user(self.previous_owner, character)
        CharacterOwnership.objects.get(character=character).delete()
        return character

    def _add_character_to_new_owner(self, character):
        with self.captureOnCommitCallbacks(execute=True):
            add_character_to_user(self.new_owner, character)

    def test_should_keep_request_when_previous_owner_is_deleted_after_move(self):
        # given
        sr = StandingRequestCharacterFactory(
            user=self.previous_owner,
            contact_id=self.character.character_id,
            effective=True,
        )
        self._add_character_to_new_owner(self.character)

        # when
        self.previous_owner.delete()

        # then
        obj = StandingRequest.objects.get()
        self.assertEqual(obj, sr)
        self.assertEqual(obj.user, self.new_owner)
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_assign_requests_and_revocations_to_new_owner(self):
        for factory in (
            StandingRequestCharacterFactory,
            StandingRevocationCharacterFactory,
        ):
            for params in (
                {},
                {"action_by": UserMainApproverFactory(), "action_date": now()},
                {"effective": True},
            ):
                with self.subTest(factory=factory.__name__, params=params):
                    # given
                    character = self._create_character_without_owner()
                    obj = factory(
                        contact_id=character.character_id,
                        user=self.previous_owner,
                        **params,
                    )
                    objects = type(obj).objects
                    expected = objects.values().get(pk=obj.pk)
                    expected["user_id"] = self.new_owner.pk

                    # when
                    self._add_character_to_new_owner(character)

                    # then
                    self.assertEqual(objects.values().get(pk=obj.pk), expected)

    def test_should_assign_revocation_without_user_to_new_owner(self):
        # given
        StandingRevocationCharacterFactory(
            contact_id=self.character.character_id, user=None
        )

        # when
        self._add_character_to_new_owner(self.character)

        # then
        self.assertEqual(StandingRevocation.objects.get().user, self.new_owner)

    def test_should_not_change_other_requests(self):
        # given
        other_character = StandingRequestCharacterFactory(user=self.previous_owner)
        corporation = StandingRequestCorporationFactory(
            user=self.previous_owner, contact_id=self.character.character_id
        )

        # when
        self._add_character_to_new_owner(self.character)

        # then
        for obj in (other_character, corporation):
            with self.subTest(obj=obj):
                obj.refresh_from_db()
                self.assertEqual(obj.user, self.previous_owner)

    def test_should_update_after_commit_only(self):
        # given
        sr = StandingRequestCharacterFactory(
            user=self.previous_owner, contact_id=self.character.character_id
        )

        # when
        with self.captureOnCommitCallbacks() as callbacks:
            add_character_to_user(self.new_owner, self.character)

        # then
        self.assertEqual(len(callbacks), 1)
        sr.refresh_from_db()
        self.assertEqual(sr.user, self.previous_owner)

    def test_should_run_one_query_only_when_character_has_no_requests(self):
        # given
        StandingRequestCharacterFactory(user=self.previous_owner)
        with self.captureOnCommitCallbacks() as callbacks:
            add_character_to_user(self.new_owner, self.character)

        # when/then
        with self.assertNumQueries(1):
            callbacks[0]()

    def test_should_store_new_owner_when_update_fails(self):
        # given
        StandingRequestCharacterFactory(
            user=self.previous_owner, contact_id=self.character.character_id
        )

        # when
        with patch(
            "standingsrequests.managers.StandingRequestManager.filter_characters",
            side_effect=DatabaseError,
        ) as mock_filter_characters:
            self._add_character_to_new_owner(self.character)

        # then
        self.assertTrue(mock_filter_characters.called)
        ownership = CharacterOwnership.objects.get(character=self.character)
        self.assertEqual(ownership.user, self.new_owner)
