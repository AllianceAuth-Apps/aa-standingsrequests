from unittest.mock import patch

from django.contrib.auth.models import User
from esi.models import Token

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.tests.auth_utils import AuthUtils
from app_utils.testdata_factories import EveCharacterFactory, UserMainFactory
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingsrequests.auth_hooks import StandingsRequestService
from standingsrequests.models import StandingRequest, StandingRevocation
from standingsrequests.tests.factories import (
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StateFactory,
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
