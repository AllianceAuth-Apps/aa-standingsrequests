"""Tests for the counters of pending requests and revocations."""

import re
from http import HTTPStatus
from unittest.mock import patch

from django.core.cache import cache
from django.urls import reverse
from eveuniverse.tests.testdata.factories_2 import EveEntityAllianceFactory

from app_utils.testing import NoSocketsTestCase, response_text

from standingsrequests.tests.factories import (
    StandingRequestCharacterFactory,
    StandingRequestCorporationFactory,
    StandingRevocationCharacterFactory,
    StandingRevocationCorporationFactory,
    UserMainApproverFactory,
    UserMainRequestorFactory,
)

MODULE_PATH = "standingsrequests.views.manage_requests"
HIDDEN = None


class PendingCountsTestCase(NoSocketsTestCase):
    """Base class for tests with a logged in approver."""

    def setUp(self):
        cache.clear()
        # class decorators would not apply to the tests of subclasses
        for patcher in (
            patch("standingsrequests.managers.create_eve_entities"),
            patch(MODULE_PATH + ".notify"),
            patch(
                MODULE_PATH + ".EveEntity.objects.resolve_name",
                return_value="Bruce Wayne",
            ),
            patch(
                "standingsrequests.core.app_config.standings_source_entity",
                return_value=EveEntityAllianceFactory(),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(UserMainApproverFactory())

    def _extract_counts(self, response, is_update: bool) -> dict[str, int | None]:
        """Return the counters by ID. Hidden counters have the value None."""
        counts = {}
        for attributes, text in re.findall(
            r'<span id="([^>]*)>(\d+)</span>', response_text(response)
        ):
            self.assertEqual('hx-swap-oob="true"' in attributes, is_update)
            element_id = attributes.split('"')[0]
            self.assertNotIn(element_id, counts)
            if "d-none" in attributes:
                self.assertEqual(text, "0")
                counts[element_id] = HIDDEN
            else:
                counts[element_id] = int(text)
        return counts


class TestUpdateCounts(PendingCountsTestCase):
    def _assert_updated(self, response, requests, revocations, total):
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            self._extract_counts(response, is_update=True),
            {
                "requests-count": requests,
                "revocations-count": revocations,
                "pending-total-count": total,
            },
        )

    def _url(self, view_name: str, obj) -> str:
        return reverse(f"standingsrequests:{view_name}", args=[obj.contact_id])

    def test_should_update_counts_when_request_is_confirmed(self):
        # given
        sr = StandingRequestCharacterFactory()
        StandingRequestCorporationFactory()
        StandingRevocationCharacterFactory()

        # when
        response = self.client.put(self._url("manage_requests_write", sr))

        # then
        self._assert_updated(response, requests=1, revocations=1, total=2)

    def test_should_update_counts_when_request_is_rejected(self):
        # given
        sr = StandingRequestCharacterFactory()
        StandingRequestCorporationFactory()
        StandingRevocationCharacterFactory()

        # when
        response = self.client.delete(self._url("manage_requests_write", sr))

        # then
        self._assert_updated(response, requests=1, revocations=1, total=2)

    def test_should_update_counts_when_revocation_is_confirmed(self):
        # given
        revocation = StandingRevocationCharacterFactory()
        StandingRevocationCorporationFactory()
        StandingRequestCharacterFactory()

        # when
        response = self.client.put(self._url("manage_revocations_write", revocation))

        # then
        self._assert_updated(response, requests=1, revocations=1, total=2)

    def test_should_update_counts_when_revocation_is_rejected(self):
        # given
        revocation = StandingRevocationCharacterFactory()
        StandingRevocationCorporationFactory()
        StandingRequestCharacterFactory()

        # when
        response = self.client.delete(self._url("manage_revocations_write", revocation))

        # then
        self._assert_updated(response, requests=1, revocations=1, total=2)

    def test_should_hide_requests_count_when_last_request_is_confirmed(self):
        # given
        sr = StandingRequestCharacterFactory()
        StandingRevocationCharacterFactory()

        # when
        response = self.client.put(self._url("manage_requests_write", sr))

        # then
        self._assert_updated(response, requests=HIDDEN, revocations=1, total=1)

    def test_should_hide_revocations_count_when_last_revocation_is_rejected(self):
        # given
        revocation = StandingRevocationCharacterFactory()
        StandingRequestCharacterFactory()

        # when
        response = self.client.delete(self._url("manage_revocations_write", revocation))

        # then
        self._assert_updated(response, requests=1, revocations=HIDDEN, total=1)

    def test_should_hide_all_counts_when_nothing_is_pending(self):
        # given
        sr = StandingRequestCharacterFactory()

        # when
        response = self.client.delete(self._url("manage_requests_write", sr))

        # then
        self._assert_updated(
            response, requests=HIDDEN, revocations=HIDDEN, total=HIDDEN
        )

    def test_should_count_pending_only(self):
        # given
        sr = StandingRequestCharacterFactory()
        StandingRequestCharacterFactory()
        StandingRequestCharacterFactory(actioned=True)
        StandingRequestCharacterFactory(effective=True)
        StandingRevocationCharacterFactory()
        StandingRevocationCharacterFactory(effective=True)

        # when
        response = self.client.put(self._url("manage_requests_write", sr))

        # then
        self._assert_updated(response, requests=1, revocations=1, total=2)

    def test_should_not_update_counts_when_not_found(self):
        # given
        confirmed_request = StandingRequestCharacterFactory(actioned=True)
        effective_revocation = StandingRevocationCharacterFactory(effective=True)

        for view_name, obj in (
            ("manage_requests_write", confirmed_request),
            ("manage_revocations_write", effective_revocation),
        ):
            for method in (self.client.put, self.client.delete):
                with self.subTest(view_name=view_name, method=method.__name__):
                    # when
                    response = method(self._url(view_name, obj))

                    # then
                    self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
                    self.assertNotContains(
                        response, "hx-swap-oob", status_code=HTTPStatus.NOT_FOUND
                    )


class TestShowCounts(PendingCountsTestCase):
    def _fetch_counts(self, view_name: str) -> dict[str, int | None]:
        response = self.client.get(reverse(f"standingsrequests:{view_name}"))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        return self._extract_counts(response, is_update=False)

    def test_should_show_counts_on_manage_page(self):
        # given
        StandingRequestCharacterFactory()
        StandingRequestCorporationFactory()
        StandingRevocationCharacterFactory()

        # when
        counts = self._fetch_counts("manage")

        # then
        self.assertEqual(
            counts,
            {"requests-count": 2, "revocations-count": 1, "pending-total-count": 3},
        )

    def test_should_hide_counts_on_manage_page_when_nothing_is_pending(self):
        # when
        counts = self._fetch_counts("manage")

        # then
        self.assertEqual(
            counts,
            {
                "requests-count": HIDDEN,
                "revocations-count": HIDDEN,
                "pending-total-count": HIDDEN,
            },
        )

    def test_should_show_total_on_other_page_for_managers(self):
        # given
        StandingRequestCharacterFactory()
        StandingRevocationCharacterFactory()

        # when
        counts = self._fetch_counts("create_requests")

        # then
        self.assertEqual(counts, {"pending-total-count": 2})

    def test_should_not_show_total_on_other_page_for_requestors(self):
        # given
        StandingRequestCharacterFactory()
        self.client.force_login(UserMainRequestorFactory())

        # when
        counts = self._fetch_counts("create_requests")

        # then
        self.assertEqual(counts, {})
