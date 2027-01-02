from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from django.utils.timezone import now
from eveuniverse.models import EveEntity

from app_utils.testdata_factories import EveCharacterFactory
from app_utils.testing import NoSocketsTestCase, add_character_to_user

from standingsrequests.models import (
    AbstractStandingsRequest,
    RequestLogEntry,
    StandingRequest,
    StandingRevocation,
)
from standingsrequests.tests.factories import (
    CharacterAffiliationFactory,
    ContactCharacterFactory,
    ContactCorporationFactory,
    ContactSetFactory,
    FrozenAuthUserFactory,
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StandingRevocationCorporationFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
)

APP_CONFIG_PATH = "standingsrequests.core.app_config"
MODELS_PATH = "standingsrequests.models"
STANDINGS_ALLIANCE_ID = 99_000_123


class TestAbstractStandingsRequest_ReportType(NoSocketsTestCase):
    def test_should_say_standing_request(self):
        # given
        sr = StandingRequestCharacterFactory()
        # then
        self.assertTrue(sr.is_standing_request)
        self.assertFalse(sr.is_standing_revocation)

    def test_should_say_standing_revocation(self):
        # given
        sr = StandingRevocationCharacterFactory()
        # then
        self.assertFalse(sr.is_standing_request)
        self.assertTrue(sr.is_standing_revocation)


class TestAbstractStandingsRequest_EvaluateEffectiveStanding(NoSocketsTestCase):
    def test_should_report_whether_standing_request_is_satisfied_only(self):
        cases = [
            ("positive standing", 10, True),
            ("negative standing", -10, False),
            ("no standing", None, False),
        ]
        for name, standing, want in cases:
            with self.subTest(name=name):
                # given
                if standing is not None:
                    contact = ContactCharacterFactory(standing=standing)
                    sr = StandingRequestCharacterFactory(contact_id=contact.contact_id)
                else:
                    sr = StandingRequestCharacterFactory()

                # when
                got = sr.evaluate_effective_standing(check_only=True)

                # then
                self.assertEqual(got, want)
                sr.refresh_from_db()
                self.assertFalse(sr.is_effective)

    def test_should_report_whether_standing_revocation_is_satisfied_only(self):
        cases = [
            ("positive standing", 10, False),
            ("negative standing", -10, True),
            ("no standing", None, True),
        ]
        for name, standing, want in cases:
            with self.subTest(name=name):
                # given
                if standing is not None:
                    contact = ContactCharacterFactory(standing=standing)
                    sr = StandingRevocationCharacterFactory(
                        contact_id=contact.contact_id
                    )
                else:
                    sr = StandingRevocationCharacterFactory()

                # when
                got = sr.evaluate_effective_standing(check_only=True)

                # then
                self.assertEqual(got, want)
                sr.refresh_from_db()
                self.assertFalse(sr.is_effective)

    def test_should_report_standing_request_as_satisfied_and_mark_as_effective(self):
        # given
        contact = ContactCharacterFactory(standing=10)
        sr = StandingRequestCharacterFactory(contact_id=contact.contact_id)

        # when
        got = sr.evaluate_effective_standing(check_only=False)

        # when
        self.assertTrue(got)
        sr.refresh_from_db()
        self.assertTrue(sr.is_effective)
        self.assertIsInstance(sr.effective_date, datetime)

    def test_should_report_standing_revocation_as_satisfied_and_mark_as_effective(self):
        # given
        sr = StandingRevocationCharacterFactory()

        # when
        got = sr.evaluate_effective_standing(check_only=False)

        # when
        self.assertTrue(got)
        sr.refresh_from_db()
        self.assertTrue(sr.is_effective)
        self.assertIsInstance(sr.effective_date, datetime)


class TestCharacterAffiliation_CharacterName(NoSocketsTestCase):
    def test_should_return_character_name(self):
        # given
        character_name = "Peter Parker"
        ca = CharacterAffiliationFactory(character__name=character_name)

        # when
        got = ca.character_name

        # then
        self.assertEqual(got, character_name)

    def test_should_return_none_when_no_character_name(self):
        # given
        character = EveEntity.objects.create(id=1999)
        ca = CharacterAffiliationFactory(character=character)

        # when/then
        self.assertIsNone(ca.character_name)


class TestContactSet(NoSocketsTestCase):
    def test_str(self):
        # given
        cs = ContactSetFactory()
        self.assertIsInstance(str(cs), str)


@patch(APP_CONFIG_PATH + ".STR_ALLIANCE_IDS", [STANDINGS_ALLIANCE_ID])
@patch("standingsrequests.managers.create_eve_entities", Mock())
class TestContactSet_GenerateStandingRequestsForBlueAlts(NoSocketsTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        EveCharacterFactory(alliance_id=STANDINGS_ALLIANCE_ID)
        cls.main_character = EveCharacterFactory(alliance_id=STANDINGS_ALLIANCE_ID)

    def test_should_create_request_when_alt_already_has_standing(self):
        # given
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory()
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(contact_set=cs, contact_id=alt.character_id, standing=5)

        # when
        cs.generate_standing_requests_for_blue_alts()

        # then
        request = StandingRequest.objects.get(contact_id=alt.character_id)
        self.assertTrue(request.is_effective)
        self.assertEqual(request.user, user)
        self.assertEqual(request.contact_id, alt.character_id)
        self.assertEqual(request.is_effective, True)
        self.assertAlmostEqual((now() - request.request_date).seconds, 0, delta=30)
        self.assertAlmostEqual((now() - request.action_date).seconds, 0, delta=30)
        self.assertAlmostEqual((now() - request.effective_date).seconds, 0, delta=30)

    def test_should_not_create_requests_for_blue_alt_if_request_already_exists(self):
        # given
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory()
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(contact_set=cs, contact_id=alt.character_id, standing=5)
        req = StandingRequestCharacterFactory(contact_id=alt.character_id, user=user)

        # when
        cs.generate_standing_requests_for_blue_alts()

        # then
        req.refresh_from_db()
        self.assertFalse(req.is_effective)

    def test_should_not_change_request_of_previous_owner(self):
        # given
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory()
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(contact_set=cs, contact_id=alt.character_id, standing=5)
        sr = StandingRequestCharacterFactory(
            contact_id=alt.character_id, effective=True
        )
        expected = StandingRequest.objects.values().get(pk=sr.pk)

        # when
        result = cs.generate_standing_requests_for_blue_alts()

        # then
        self.assertEqual(result, 0)
        self.assertEqual(StandingRequest.objects.values().get(), expected)
        self.assertFalse(RequestLogEntry.objects.exists())

    @patch("standingsrequests.managers.SR_NOTIFICATIONS_ENABLED", False)
    @patch("standingsrequests.managers.app_config.standings_source_entity", Mock())
    def test_should_make_pending_request_of_previous_owner_effective_for_new_owner(
        self,
    ):
        # given
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory()
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(contact_set=cs, contact_id=alt.character_id, standing=5)
        StandingRequestCharacterFactory(contact_id=alt.character_id)

        # when
        cs.generate_standing_requests_for_blue_alts()
        StandingRequest.objects.process_requests()

        # then
        sr = StandingRequest.objects.get()
        self.assertTrue(sr.is_effective)
        self.assertEqual(sr.user, user)

    def test_should_not_create_request_when_revocation_exists(self):
        # given
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory()
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(contact_set=cs, contact_id=alt.character_id, standing=5)
        StandingRevocationCharacterFactory(contact_id=alt.character_id)

        # when
        cs.generate_standing_requests_for_blue_alts()

        # then
        self.assertFalse(StandingRequest.objects.exists())

    def test_should_not_create_requests_for_non_blue_alts(self):
        # given
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory()
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(
            contact_set=cs, contact_id=alt.character_id, standing=-10
        )

        # when
        cs.generate_standing_requests_for_blue_alts()

        # then
        self.assertFalse(
            StandingRequest.objects.filter(contact_id=alt.character_id).exists()
        )

    def test_should_not_create_requests_for_alts_in_organization(self):
        # given
        user = UserMainRequestorFactory(main_character__character=self.main_character)
        alt = EveCharacterFactory(alliance_id=STANDINGS_ALLIANCE_ID)
        add_character_to_user(user, alt, scopes=["dummy"])
        cs = ContactSetFactory()
        ContactCharacterFactory(contact_set=cs, contact_id=alt.character_id, standing=5)

        # when
        cs.generate_standing_requests_for_blue_alts()

        # then
        self.assertFalse(
            StandingRequest.objects.filter(contact_id=alt.character_id).exists()
        )


class TestStandingRequest_IsStandingSatisfied(NoSocketsTestCase):
    def test_is_standing_satisfied(self):
        class MyStandingRequest(AbstractStandingsRequest):
            EXPECT_STANDING_LTEQ = 5.0
            EXPECT_STANDING_GTEQ = 0.0

        self.assertTrue(MyStandingRequest.is_standing_satisfied(5))
        self.assertTrue(MyStandingRequest.is_standing_satisfied(0))
        self.assertFalse(MyStandingRequest.is_standing_satisfied(-10))
        self.assertFalse(MyStandingRequest.is_standing_satisfied(10))
        self.assertFalse(MyStandingRequest.is_standing_satisfied(None))


class TestStandingRequest_TestMarkStandingActioned(NoSocketsTestCase):
    def test_should_mark_standing_as_actioned(self):
        # given
        sr = StandingRequestCharacterFactory()
        approver = UserMainApproverFactory()

        # when
        sr.mark_actioned(approver)

        # then
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, approver)
        self.assertIsInstance(sr.action_date, datetime)
        self.assertEqual(sr.reason, StandingRequest.Reason.NONE)

    def test_should_mark_standing_as_actioned_with_reason(self):
        # given
        sr = StandingRequestCharacterFactory()
        approver = UserMainApproverFactory()

        # when
        sr.mark_actioned(user=approver, reason=StandingRequest.Reason.STANDING_IN_GAME)

        # then
        sr.refresh_from_db()
        self.assertEqual(sr.action_by, approver)
        self.assertIsInstance(sr.action_date, datetime)
        self.assertEqual(sr.reason, StandingRequest.Reason.STANDING_IN_GAME)


class TestStandingRequest_MarkEffective(NoSocketsTestCase):
    def test_should_mark_standing_as_effective(self):
        # given
        contact = ContactCharacterFactory(standing=10)
        sr = StandingRequestCharacterFactory(contact_id=contact.contact_id)

        # when
        sr.mark_effective()

        # then
        sr.refresh_from_db()
        self.assertTrue(sr.is_effective)
        self.assertTrue(sr.effective_date)

    def test_mark_standing_effective_with_date(self):
        # given
        contact = ContactCharacterFactory(standing=10)
        sr = StandingRequestCharacterFactory(contact_id=contact.contact_id)
        my_date = now() - timedelta(hours=4)

        # when
        sr.mark_effective(date=my_date)

        # then
        sr.refresh_from_db()
        self.assertTrue(sr.is_effective)
        self.assertEqual(sr.effective_date, my_date)


class TestStandingRequest_CheckActionedTimeout(NoSocketsTestCase):
    def test_should_return_none_when_already_effective(self):
        # given
        ContactSetFactory()
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        self.assertIsNone(sr.check_actioned_timeout())

    def test_should_return_none_when_not_effective(self):
        # given
        ContactSetFactory()
        sr = StandingRequestCharacterFactory()

        # when
        self.assertIsNone(sr.check_actioned_timeout())

    def test_check_standing_actioned_timeout_after_deadline(self):
        # given
        ContactSetFactory()
        approver = UserMainApproverFactory()
        sr = StandingRequestCharacterFactory(
            action_by=approver,
            action_date=now() - timedelta(hours=25),
            is_effective=False,
        )

        # when
        got = sr.check_actioned_timeout()

        # then
        self.assertTrue(got)
        sr.refresh_from_db()
        self.assertIsNone(sr.action_by)
        self.assertIsNone(sr.action_date)

    def test_should_reset_when_timed_out_and_manager_was_deleted(self):
        for factory in [
            StandingRequestCharacterFactory,
            StandingRevocationCharacterFactory,
        ]:
            with self.subTest(factory=factory.__name__):
                # given
                ContactSetFactory()
                manager = UserMainApproverFactory()
                obj = factory(
                    action_by=manager, action_date=now() - timedelta(hours=25)
                )
                manager.delete()
                obj.refresh_from_db()

                # when
                got = obj.check_actioned_timeout()

                # then
                self.assertTrue(got)
                obj.refresh_from_db()
                self.assertTrue(obj.is_pending)

    def test_should_not_reset_before_timeout_when_manager_was_deleted(self):
        for factory in [
            StandingRequestCharacterFactory,
            StandingRevocationCharacterFactory,
        ]:
            with self.subTest(factory=factory.__name__):
                # given
                ContactSetFactory()
                manager = UserMainApproverFactory()
                obj = factory(action_by=manager, action_date=now())
                manager.delete()
                obj.refresh_from_db()

                # when
                got = obj.check_actioned_timeout()

                # then
                self.assertIs(got, False)
                obj.refresh_from_db()
                self.assertTrue(obj.is_actioned)

    def test_should_return_false_when_action_has_not_timed_out(self):
        # given
        ContactSetFactory()
        my_request = StandingRequestCharacterFactory(actioned=True)

        # when
        got = my_request.check_actioned_timeout()

        # then
        self.assertFalse(got)

    def test_should_return_none_when_no_contact_set_found(self):
        # given
        sr = StandingRequestCharacterFactory(actioned=True)

        # when
        got = sr.check_actioned_timeout()

        # then
        self.assertIsNone(got)


class TestStandingRequest_Delete(NoSocketsTestCase):
    def test_should_delete_and_not_add_revocation_when_not_effective(self):
        # given
        sr = StandingRequestCharacterFactory()

        # when
        sr.delete()

        # then
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())
        self.assertFalse(
            StandingRevocation.objects.filter(contact_id=sr.contact_id).exists()
        )

    def test_should_delete_and_add_revocation_when_effective(self):
        # given
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        sr.delete()

        # then
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())
        self.assertTrue(
            StandingRevocation.objects.filter(contact_id=sr.contact_id).exists()
        )

    def test_delete_for_effective_add_revocation_and_reason(self):
        # given
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        sr.delete(reason=AbstractStandingsRequest.Reason.REVOKED_IN_GAME)

        # then
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())
        obj = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertEqual(obj.reason, AbstractStandingsRequest.Reason.REVOKED_IN_GAME)

    def test_should_add_revocation_with_user_of_request(self):
        # given
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        sr.delete()

        # then
        obj = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertEqual(obj.user, sr.user)

    def test_should_add_revocation_without_user_when_requested(self):
        # given
        sr = StandingRequestCharacterFactory(effective=True)

        # when
        sr.delete(revocation_user=None)

        # then
        obj = StandingRevocation.objects.get(contact_id=sr.contact_id)
        self.assertIsNone(obj.user)

    def test_should_delete_and_add_revocation_when_actioned(self):
        # given
        sr = StandingRequestCharacterFactory(actioned=True)

        # when
        sr.delete()

        # then
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())
        self.assertTrue(
            StandingRevocation.objects.filter(contact_id=sr.contact_id).exists()
        )

    def test_should_add_revocation_when_actioned_and_manager_was_deleted(self):
        # given
        sr = StandingRequestCharacterFactory(actioned=True)
        sr.action_by.delete()
        sr.refresh_from_db()

        # when
        sr.delete()

        # then
        self.assertTrue(
            StandingRevocation.objects.filter(contact_id=sr.contact_id).exists()
        )

    def test_should_delete_and_add_revocation_when_open_and_has_standing_in_game(self):
        for request_factory, contact_factory in [
            (StandingRequestCharacterFactory, ContactCharacterFactory),
            (StandingRequestCorporationFactory, ContactCorporationFactory),
        ]:
            for standing in [0.1, 5, 10]:
                with self.subTest(factory=request_factory.__name__, standing=standing):
                    # given
                    sr = request_factory()
                    contact_factory(contact_id=sr.contact_id, standing=standing)

                    # when
                    sr.delete(reason=AbstractStandingsRequest.Reason.OWNER_REQUEST)

                    # then
                    self.assertFalse(
                        StandingRequest.objects.filter(
                            contact_id=sr.contact_id
                        ).exists()
                    )
                    obj = StandingRevocation.objects.get(contact_id=sr.contact_id)
                    self.assertTrue(obj.is_pending)
                    self.assertEqual(obj.contact_type_id, sr.contact_type_id)
                    self.assertEqual(obj.user, sr.user)
                    self.assertEqual(
                        obj.reason, AbstractStandingsRequest.Reason.OWNER_REQUEST
                    )

    def test_should_not_add_revocation_when_open_and_standing_is_not_positive(self):
        for standing in [0, -5, -10]:
            with self.subTest(standing=standing):
                # given
                sr = StandingRequestCharacterFactory()
                ContactCharacterFactory(contact_id=sr.contact_id, standing=standing)

                # when
                sr.delete()

                # then
                self.assertFalse(StandingRequest.objects.exists())
                self.assertFalse(StandingRevocation.objects.exists())

    def test_should_not_add_revocation_when_only_other_contact_has_standing(self):
        # given
        sr = StandingRequestCharacterFactory()
        ContactCharacterFactory(standing=5)

        # when
        sr.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_not_add_revocation_when_open_and_standing_was_removed(self):
        # given
        sr = StandingRequestCharacterFactory()
        ContactCharacterFactory(
            contact_set=ContactSetFactory(date=now() - timedelta(hours=1)),
            contact_id=sr.contact_id,
            standing=5,
        )
        ContactSetFactory()

        # when
        sr.delete()

        # then
        self.assertFalse(StandingRequest.objects.exists())
        self.assertFalse(StandingRevocation.objects.exists())

    def test_should_not_add_second_revocation_when_open_and_has_standing(self):
        for state, action_date in [("open", None), ("actioned", now())]:
            with self.subTest(state=state):
                # given
                sr = StandingRequestCharacterFactory()
                ContactCharacterFactory(contact_id=sr.contact_id, standing=5)
                revocation = StandingRevocationCharacterFactory(
                    contact_id=sr.contact_id, action_date=action_date
                )

                # when
                sr.delete()

                # then
                self.assertFalse(StandingRequest.objects.exists())
                self.assertEqual(
                    StandingRevocation.objects.get(contact_id=sr.contact_id),
                    revocation,
                )

    def test_should_delete_and_not_add_revocation_when_effective_and_revocation_exists(
        self,
    ):
        # given
        rq = StandingRequestCharacterFactory(effective=True)
        StandingRevocationCharacterFactory(standing_request=rq)

        # when
        rq.delete()

        # then
        self.assertFalse(StandingRequest.objects.filter(pk=rq.pk).exists())
        self.assertEqual(
            StandingRevocation.objects.filter(contact_id=rq.contact_id).count(), 1
        )

    def test_should_delete_and_not_add_revocation_when_revocation_is_actioned(self):
        # given
        sr = StandingRequestCharacterFactory(effective=True)
        revocation = StandingRevocationCharacterFactory(
            contact_id=sr.contact_id, action_date=now()
        )

        # when
        sr.delete()

        # then
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())
        self.assertEqual(StandingRevocation.objects.get(), revocation)


@patch(APP_CONFIG_PATH + ".STR_ALLIANCE_IDS", [STANDINGS_ALLIANCE_ID])
@patch(APP_CONFIG_PATH + ".SR_OPERATION_MODE", "alliance")
class TestStandingRequest_Remove_Character(NoSocketsTestCase):
    def test_should_remove_pending_character_request(self):
        # given
        character = EveCharacterFactory()
        sr = StandingRequestCharacterFactory(contact_id=character.character_id)

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_add_revocation_when_open_character_request_has_standing(self):
        # given
        character = EveCharacterFactory()
        sr = StandingRequestCharacterFactory(contact_id=character.character_id)
        ContactCharacterFactory(contact_id=sr.contact_id, standing=5)

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.user, sr.user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.OWNER_REQUEST)

    def test_should_not_remove_character_request_when_member_of_standing_organization(
        self,
    ):
        # given
        character = EveCharacterFactory(alliance_id=STANDINGS_ALLIANCE_ID)
        sr = StandingRequestCharacterFactory(contact_id=character.character_id)

        # when
        got = sr.remove()

        # then
        self.assertFalse(got)
        self.assertTrue(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_not_remove_character_request_when_it_has_pending_revocation(
        self,
    ):
        # given
        character = EveCharacterFactory()
        ContactCharacterFactory(contact_id=character.character_id)
        sr = StandingRequestCharacterFactory(contact_id=character.character_id)
        StandingRevocationCharacterFactory(contact_id=character.character_id)

        # when
        got = sr.remove()

        # then
        self.assertFalse(got)
        self.assertTrue(StandingRequest.objects.filter(pk=sr.pk).exists())


class TestStandingRequest_Remove_Corporation(NoSocketsTestCase):
    def test_should_remove_initial_corporation_request(self):
        # given
        sr = StandingRequestCorporationFactory()

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_add_revocation_when_open_corporation_request_has_standing(self):
        # given
        sr = StandingRequestCorporationFactory()
        ContactCorporationFactory(contact_id=sr.contact_id, standing=5)

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertFalse(StandingRequest.objects.exists())
        revocation = StandingRevocation.objects.get()
        self.assertEqual(revocation.user, sr.user)
        self.assertEqual(revocation.reason, StandingRevocation.Reason.OWNER_REQUEST)

    def test_should_remove_pending_corporation_request(self):
        # given
        sr = StandingRequestCorporationFactory(pending=True)

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_remove_actioned_corporation_request(self):
        # given
        sr = StandingRequestCorporationFactory(actioned=True)

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_add_revocation_when_actioned_and_manager_was_deleted(self):
        # given
        sr = StandingRequestCorporationFactory(actioned=True)
        sr.action_by.delete()
        sr.refresh_from_db()

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertFalse(StandingRequest.objects.filter(pk=sr.pk).exists())
        self.assertTrue(
            StandingRevocation.objects.filter(contact_id=sr.contact_id).exists()
        )

    def test_should_not_remove_corporation_request_with_revocation_when_not_satisfied(
        self,
    ):
        # given
        ContactSetFactory()
        sr = StandingRequestCorporationFactory()
        StandingRevocationCorporationFactory(contact_id=sr.contact_id)

        # when
        got = sr.remove()

        # then
        self.assertFalse(got)
        self.assertTrue(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_not_remove_corporation_request_with_revocation_when_no_standing(
        self,
    ):
        # given
        sr = StandingRequestCorporationFactory()
        StandingRevocationCorporationFactory(contact_id=sr.contact_id)

        # when
        got = sr.remove()

        # then
        self.assertFalse(got)
        self.assertTrue(StandingRequest.objects.filter(pk=sr.pk).exists())

    def test_should_not_add_second_revocation_when_corporation_revocation_is_actioned(
        self,
    ):
        # given
        contact = ContactCorporationFactory(standing=5)
        sr = StandingRequestCorporationFactory(
            contact_id=contact.contact_id, effective=True
        )
        revocation = StandingRevocationCorporationFactory(
            contact_id=contact.contact_id, action_date=now()
        )

        # when
        sr.remove()

        # then
        self.assertEqual(StandingRevocation.objects.get(), revocation)

    def test_should_not_remove_corporation_request_with_revocation_when_satisfied(
        self,
    ):
        # given
        contact = ContactCorporationFactory(standing=5)
        sr = StandingRequestCorporationFactory(
            contact_id=contact.contact_id, actioned=True
        )
        StandingRevocationCorporationFactory(contact_id=contact.contact_id)

        # when
        got = sr.remove()

        # then
        self.assertTrue(got)
        self.assertTrue(StandingRequest.objects.filter(pk=sr.pk).exists())


class TestGatherEntityIds(NoSocketsTestCase):
    def test_should_gather_all_entity_ids(self):
        # given
        alt = FrozenAuthUserFactory(create_faction=True)

        # when
        result = alt.entity_ids()

        # then
        expected = {
            alt.alliance.id,
            alt.character.id,
            alt.corporation.id,
            alt.faction.id,
        }
        self.assertSetEqual(result, expected)

    def test_should_gather_entity_ids_and_ignore_none_values(self):
        # given
        alt = FrozenAuthUserFactory()

        # when
        result = alt.entity_ids()

        # then
        expected = {alt.alliance.id, alt.character.id, alt.corporation.id}
        self.assertSetEqual(result, expected)
