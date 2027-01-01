"""Views for effective standing requests."""

from django.contrib.auth.decorators import login_required, permission_required
from django.http import JsonResponse
from django.utils.html import escape, format_html
from django.utils.translation import gettext as _
from django.views.decorators.cache import cache_page

from allianceauth.services.hooks import get_extension_logger
from app_utils.logging import LoggerAddTag

from standingsrequests import __title__
from standingsrequests.app_settings import SR_PAGE_CACHE_SECONDS
from standingsrequests.constants import DATETIME_FORMAT_PY
from standingsrequests.models import StandingRequest

from ._common import compose_standing_requests_data

logger = LoggerAddTag(get_extension_logger(__name__), __title__)

ICON_WITH_TEXT_HTML = '<i class="fas fa-{} fa-fw text-{}" title="{}"></i> {}'


@login_required
@permission_required("standingsrequests.affect_standings")
@cache_page(SR_PAGE_CACHE_SECONDS)
def effective_requests_data(request):  # noqa: ARG001
    """Return all effective requests as JSON."""
    requests = (
        StandingRequest.objects.filter(is_effective=True)
        .select_related("user__profile")
        .order_by("-request_date")
    )
    requests_data = compose_standing_requests_data(requests, quick_check=True)
    for req in requests_data:
        req["request_date_str"] = {
            "display": req["request_date"].strftime(DATETIME_FORMAT_PY),
            "sort": req["request_date"].isoformat(),
        }
        req["labels_str"] = escape(", ".join(req["labels"]))
        req["scopes_state_html"] = format_html(
            ICON_WITH_TEXT_HTML,
            *(
                ("check", "success", _("Has required scopes"))
                if req["has_scopes"]
                else ("question", "secondary", _("Scopes could not be checked"))
                if req["has_scopes"] is None
                else ("times", "danger", _("Does not have required scopes"))
            ),
            req["state"],
        )
        req["effective_html"] = format_html(
            ICON_WITH_TEXT_HTML,
            *(
                ("check", "success", _("Standing Effective"))
                if req["is_effective"]
                else ("times", "danger", _("Standing not effective"))
            ),
            req["action_by"],
        )
        for key in (
            "corporation_name",
            "alliance_name",
            "main_character_name",
            "state",
            "action_by",
        ):
            req[key] = escape(req[key])
        # remove columns that are not needed to reduce data volume
        del req["request_date"]
        del req["reason"]
        del req["main_character_ticker"]
        del req["main_character_icon_url"]
        del req["contact_icon_url"]
        del req["corporation_id"]
        del req["alliance_id"]
        del req["labels"]
        del req["is_effective"]
        del req["is_character"]
        del req["is_corporation"]
        del req["actioned"]
    return JsonResponse({"data": requests_data})
