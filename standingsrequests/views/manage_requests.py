"""Views for managing requests and revocations."""

from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseNotFound
from django.shortcuts import get_object_or_404, render
from django.utils.translation import gettext_lazy as _
from eveuniverse.models import EveEntity

from allianceauth.notifications import notify
from allianceauth.services.hooks import get_extension_logger
from app_utils.logging import LoggerAddTag

from standingsrequests import __title__
from standingsrequests.app_settings import SR_NOTIFICATIONS_ENABLED
from standingsrequests.constants import DATETIME_FORMAT_HTML
from standingsrequests.core import app_config
from standingsrequests.models import (
    RequestLogEntry,
    StandingRequest,
    StandingRevocation,
)

from ._common import add_common_context, compose_standing_requests_data

logger = LoggerAddTag(get_extension_logger(__name__), __title__)


@login_required
@permission_required("standingsrequests.affect_standings")
def manage_requests(request: HttpResponse):
    """Render the page for managing requests and revocations."""
    context = {
        "organization": app_config.standings_source_entity(),
        "requests_count": StandingRequest.objects.pending_requests().count(),
        "revocations_count": StandingRevocation.objects.pending_requests().count(),
        "page_title": _("Manage Requests"),
    }
    return render(
        request,
        "standingsrequests/manage_requests.html",
        add_common_context(context),
    )


@login_required
@permission_required("standingsrequests.affect_standings")
def manage_requests_list(request):
    """Render the list of pending requests."""
    requests_qs = StandingRequest.objects.pending_requests()
    requests_data = compose_standing_requests_data(requests_qs)
    context = {"DATETIME_FORMAT_HTML": DATETIME_FORMAT_HTML, "requests": requests_data}
    return render(
        request, "standingsrequests/partials/manage_requests_list.html", context
    )


@login_required
@permission_required("standingsrequests.affect_standings")
def manage_revocations_list(request):
    """Render the list of pending revocations."""
    revocations_qs = StandingRevocation.objects.pending_requests()
    revocations_data = compose_standing_requests_data(revocations_qs)
    context = {
        "DATETIME_FORMAT_HTML": DATETIME_FORMAT_HTML,
        "revocations": revocations_data,
    }
    return render(
        request, "standingsrequests/partials/manage_revocations_list.html", context
    )


def _render_pending_counts(request: HttpRequest) -> HttpResponse:
    """Render the counters, so that htmx updates them on the page."""
    requests_count = StandingRequest.objects.pending_requests().count()
    revocations_count = StandingRevocation.objects.pending_requests().count()
    context = {
        "requests_count": requests_count,
        "revocations_count": revocations_count,
        "pending_total_count": requests_count + revocations_count,
    }
    return render(
        request, "standingsrequests/partials/pending_counts_update.html", context
    )


# TODO: Combine views manage_requests_write and manage_revocations_write


@login_required
@permission_required("standingsrequests.affect_standings")
def manage_requests_write(request: HttpRequest, contact_id):
    """Confirm (PUT) or reject (DELETE) a standing request."""
    contact_id = int(contact_id)
    logger.debug("manage_requests_write called by %s", request.user)
    if request.method == "PUT":
        actioned = 0
        for r in StandingRequest.objects.pending_requests().filter(
            contact_id=contact_id
        ):
            r.mark_actioned(request.user)
            RequestLogEntry.objects.create_from_standing_request(
                r, RequestLogEntry.Action.CONFIRMED, request.user
            )
            actioned += 1
        if actioned > 0:
            return _render_pending_counts(request)
        return HttpResponseNotFound()

    if request.method == "DELETE":
        standing_request = get_object_or_404(
            StandingRequest.objects.pending_requests(), contact_id=contact_id
        )
        RequestLogEntry.objects.create_from_standing_request(
            standing_request, RequestLogEntry.Action.REJECTED, request.user
        )
        standing_request.delete()
        if SR_NOTIFICATIONS_ENABLED:
            entity_name = EveEntity.objects.resolve_name(contact_id)
            title = _("Standing request for %s rejected") % entity_name
            message = _(
                "Your standing request for %(character)s has been rejected by %(user)s."
            ) % {
                "character": entity_name,
                "user": request.user,
            }

            notify(user=standing_request.user, title=title, message=message)
        return _render_pending_counts(request)

    return HttpResponseNotFound()


@login_required
@permission_required("standingsrequests.affect_standings")
def manage_revocations_write(request: HttpRequest, contact_id):
    """Confirm (PUT) or reject (DELETE) a standing revocation."""
    contact_id = int(contact_id)
    logger.debug(
        "manage_revocations_write called by %s for contact_id %s",
        str(request.user),
        contact_id,
    )
    if request.method == "PUT":
        actioned = 0
        for r in StandingRevocation.objects.pending_requests().filter(
            contact_id=contact_id
        ):
            r.mark_actioned(request.user)
            RequestLogEntry.objects.create_from_standing_request(
                r, RequestLogEntry.Action.CONFIRMED, request.user
            )
            actioned += 1

        if actioned > 0:
            return _render_pending_counts(request)

        return HttpResponseNotFound()

    if request.method == "DELETE":
        standing_revocations_qs = StandingRevocation.objects.pending_requests().filter(
            contact_id=contact_id
        )
        standing_revocation = standing_revocations_qs.first()
        if not standing_revocation:
            raise Http404

        RequestLogEntry.objects.create_from_standing_request(
            standing_revocation, RequestLogEntry.Action.REJECTED, request.user
        )
        standing_revocations_qs.delete()
        if SR_NOTIFICATIONS_ENABLED and standing_revocation.user:
            entity_name = EveEntity.objects.resolve_name(contact_id)
            title = _("Standing revocation for %s rejected") % entity_name
            message = _(
                "Your standing revocation for %(character)s "
                "has been rejected by %(user)s."
            ) % {"character": entity_name, "user": request.user}

            notify(user=standing_revocation.user, title=title, message=message)
        return _render_pending_counts(request)

    return HttpResponseNotFound()
