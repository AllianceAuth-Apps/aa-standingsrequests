from app_utils.testdata_factories import UserMainFactory
from app_utils.testing import NoSocketsTestCase

from standingsrequests.auth_hooks import StandingsRequestService
from standingsrequests.models import StandingRequest, StandingRevocation
from standingsrequests.tests.factories import (
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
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

    def test_should_delete_pending_request_only_when_user_lost_access(self):
        # given
        user = UserMainFactory()
        StandingRequestCharacterFactory(user=user)

        # when
        StandingsRequestService().validate_user(user)

        # then
        self.assertFalse(StandingRequest.objects.exists())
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

    def test_should_revoke_effective_standing_when_user_lost_main_character(self):
        # given
        user = UserMainRequestorFactory()
        sr = StandingRequestCharacterFactory(user=user, effective=True)
        user.profile.main_character = None

        # when
        user.profile.save()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertIsNone(revocation.user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.LOST_PERMISSION)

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
