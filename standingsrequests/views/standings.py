"""Views for current standings."""

from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import QuerySet
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils.html import escape
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_page
from django.views.decorators.vary import vary_on_cookie
from eveuniverse.models import EveEntity

from allianceauth.authentication.models import CharacterOwnership
from allianceauth.eveonline.models import EveCharacter
from allianceauth.services.hooks import get_extension_logger
from app_utils.logging import LoggerAddTag

from standingsrequests import __title__
from standingsrequests.app_settings import SR_PAGE_CACHE_SECONDS
from standingsrequests.core import app_config, scopes
from standingsrequests.core.contact_types import ContactTypeId
from standingsrequests.core.writers import UnicodeWriter
from standingsrequests.models import Contact, ContactSet, StandingRequest

from ._common import DEFAULT_ICON_SIZE, add_common_context, label_with_icon

logger = LoggerAddTag(get_extension_logger(__name__), __title__)


@login_required
@permission_required("standingsrequests.request_standings")
def standings(request):
    """Render the page with all current standings."""
    try:
        contact_set = ContactSet.objects.latest()
    except ContactSet.DoesNotExist:
        contact_set = None

    organization = app_config.standings_source_entity()
    last_update = contact_set.date if contact_set else None
    character_count = contact_set.contacts.filter(
        eve_entity__category=EveEntity.CATEGORY_CHARACTER
    ).count()
    corporation_count = contact_set.contacts.filter(
        eve_entity__category=EveEntity.CATEGORY_CORPORATION
    ).count()
    alliance_count = contact_set.contacts.filter(
        eve_entity__category=EveEntity.CATEGORY_ALLIANCE
    ).count()
    context = {
        "lastUpdate": last_update,
        "organization": organization,
        "show_mains": request.user.has_perm("standingsrequests.view"),
        "page_title": _("Standings"),
        "character_count": character_count,
        "corporation_count": corporation_count,
        "alliance_count": alliance_count,
    }
    return render(
        request,
        "standingsrequests/standings.html",
        add_common_context(context),
    )


@login_required
@permission_required("standingsrequests.request_standings")
@cache_page(SR_PAGE_CACHE_SECONDS)
@vary_on_cookie
def character_standings_data(request):
    """Return standings of characters as JSON."""
    try:
        contacts = ContactSet.objects.latest()
    except ContactSet.DoesNotExist:
        return JsonResponse({"data": []})

    character_contacts_qs: QuerySet[Contact] = (
        contacts.contacts.filter_characters()
        .select_related(
            "eve_entity",
            "eve_entity__character_affiliation",
            "eve_entity__character_affiliation__corporation",
            "eve_entity__character_affiliation__alliance",
            "eve_entity__character_affiliation__faction",
            "eve_entity__character_affiliation__eve_character",
            "eve_entity__character_affiliation__eve_character__character_ownership__user",
            "eve_entity__character_affiliation__eve_character__character_ownership__user__profile__main_character",
            "eve_entity__character_affiliation__eve_character__character_ownership__user__profile__state",
        )
        .prefetch_related("labels")
        .order_by("eve_entity__name")
    )
    characters_data = []
    for contact in character_contacts_qs:
        character_name_html = label_with_icon(
            contact.eve_entity.icon_url(), contact.eve_entity.name
        )
        if request.user.has_perm("standingsrequests.view"):
            (
                state,
                main_character_name,
                main_character_html,
            ) = _identify_main_for_character(contact)
        else:
            state = main_character_name = main_character_html = ""
        corporation_name, alliance_name, faction_name = _identify_character_assoc(
            contact
        )
        labels = contact.labels_sorted
        characters_data.append(
            {
                "character_id": contact.eve_entity_id,
                "character_name_html": {
                    "display": character_name_html,
                    "sort": contact.eve_entity.name,
                },
                "corporation_name": escape(corporation_name),
                "alliance_name": escape(alliance_name),
                "faction_name": escape(faction_name),
                "standing": contact.standing if contact.standing else "",
                "labels_str": escape(", ".join(labels)),
                "main_character_name": escape(main_character_name),
                "main_character_html": {
                    "display": main_character_html,
                    "sort": main_character_name,
                },
                "state": escape(state),
            }
        )
    return JsonResponse({"data": characters_data})


def _identify_main_for_character(contact):
    try:
        character = contact.eve_entity.character_affiliation.eve_character
        user = character.character_ownership.user
    except (AttributeError, ObjectDoesNotExist):
        state = main_character_name = "-"
        main_character_html = ""
    else:
        main = user.profile.main_character
        state = user.profile.state.name if user.profile.state else "-"
        if main:
            main_character_name = main.character_name
            main_character_ticker = main.corporation_ticker
            main_character_icon_url = main.portrait_url(DEFAULT_ICON_SIZE)
            main_character_html = label_with_icon(
                main_character_icon_url,
                f"[{main_character_ticker}] {main_character_name}",
            )
        else:
            main_character_name = "No main associated"
            main_character_html = ""

    return state, main_character_name, main_character_html


def _identify_character_assoc(contact):
    try:
        assoc = contact.eve_entity.character_affiliation
    except (AttributeError, ObjectDoesNotExist):
        corporation_name = "?"
        alliance_name = "?"
        faction_name = "?"
    else:
        corporation_name = assoc.corporation.name
        alliance_name = assoc.alliance.name if assoc.alliance else ""
        faction_name = assoc.faction.name if assoc.faction else ""
    return corporation_name, alliance_name, faction_name


@login_required
@permission_required("standingsrequests.download")
def download_pilot_standings(request):
    """Return standings as CSV file."""
    logger.info("download_pilot_standings called by %s", request.user)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="standings.csv"'
    writer = UnicodeWriter(response)
    try:
        contacts = ContactSet.objects.latest()
    except ContactSet.DoesNotExist:
        contacts = ContactSet()
    writer.writerow(
        [
            "character_id",
            "character_name",
            "corporation_id",
            "corporation_name",
            "corporation_ticker",
            "alliance_id",
            "alliance_name",
            "has_scopes",
            "state",
            "main_character_name",
            "main_character_ticker",
            "standing",
            "labels",
        ]
    )

    # lets request make sure all info is there in bulk
    character_contacts: QuerySet[Contact] = contacts.contacts.select_related(
        "eve_entity"
    ).order_by("eve_entity__name")
    EveEntity.objects.bulk_resolve_names([p.contact_id for p in character_contacts])

    for pilot_standing in character_contacts:
        try:
            character = EveCharacter.objects.get(character_id=pilot_standing.contact_id)
        except EveCharacter.DoesNotExist:
            character = None

        main = None
        state = None
        try:
            ownership = CharacterOwnership.objects.select_related(
                "user",
                "user__profile__state",
                "user__profile__main_character",
            ).get(character=character)
        except CharacterOwnership.DoesNotExist:
            main_character_name = ""
            main = None
            user = None
        else:
            user = ownership.user
            state = ownership.user.profile.state.name
            main = ownership.user.profile.main_character
            if main is None:
                main_character_name = ""
            else:
                main_character_name = main.character_name

        has_scopes = (
            scopes.user_can_request_standing_for_character(
                user=user, character=character, quick_check=True
            )
            if user
            else False
        )

        pilot = [
            pilot_standing.eve_entity.id,
            pilot_standing.eve_entity.name,
            character.corporation_id if character else "",
            character.corporation_name if character else "",
            character.corporation_ticker if character else "",
            character.alliance_id if character else "",
            character.alliance_name if character else "",
            has_scopes,
            state,
            main_character_name,
            main.corporation_ticker if main else "",
            pilot_standing.standing,
            ", ".join([label.name for label in pilot_standing.labels.all()]),
        ]
        writer.writerow([str(v) if v is not None else "" for v in pilot])
    return response


@login_required
@permission_required("standingsrequests.request_standings")
@cache_page(SR_PAGE_CACHE_SECONDS)
@vary_on_cookie
def corporation_standings_data(request):
    """Return standings of corporations as JSON."""
    try:
        contacts = ContactSet.objects.latest()
    except ContactSet.DoesNotExist:
        return JsonResponse({"data": []})

    corporations_qs: QuerySet[Contact] = (
        contacts.contacts.filter_corporations()
        .select_related(
            "eve_entity",
            "eve_entity__corporation_details",
            "eve_entity__corporation_details__alliance",
            "eve_entity__corporation_details__faction",
        )
        .prefetch_related("labels")
        .order_by("eve_entity__name")
    )

    relevant_standing_requests = StandingRequest.objects.filter(
        contact_type_id=ContactTypeId.CORPORATION
    ).filter(
        contact_id__in=list(corporations_qs.values_list("eve_entity_id", flat=True))
    )
    standings_requests = {obj.contact_id: obj for obj in relevant_standing_requests}

    corporations_data = []
    for contact in corporations_qs:
        alliance_name, faction_name = _identify_corporation_organizations(contact)
        if request.user.has_perm("standingsrequests.view"):
            (
                main_character_name,
                main_character_html,
                state_name,
            ) = _identify_corporation_main(standings_requests, contact)
        else:
            main_character_name = main_character_html = state_name = ""

        labels_str = ", ".join(contact.labels_sorted)
        corporation_html = label_with_icon(
            contact.eve_entity.icon_url(DEFAULT_ICON_SIZE), contact.eve_entity.name
        )
        corporations_data.append(
            {
                "alliance_name": escape(alliance_name),
                "corporation_html": {
                    "display": corporation_html,
                    "sort": contact.eve_entity.name,
                },
                "corporation_id": contact.eve_entity_id,
                "faction_name": escape(faction_name),
                "labels_str": escape(labels_str),
                "main_character_name": escape(main_character_name),
                "main_character_html": {
                    "display": main_character_html,
                    "sort": main_character_name,
                },
                "standing": contact.standing,
                "state": escape(state_name),
            }
        )
    return JsonResponse({"data": corporations_data})


def _identify_corporation_organizations(contact):
    try:
        corporation_details = contact.eve_entity.corporation_details
    except (ObjectDoesNotExist, AttributeError):
        alliance_name = "?"
        faction_name = "?"
    else:
        alliance = corporation_details.alliance
        if alliance:
            alliance_name = alliance.name
        else:
            alliance_name = ""
        faction = corporation_details.faction
        if faction:
            faction_name = faction.name
        else:
            faction_name = ""
    return alliance_name, faction_name


def _identify_corporation_main(standings_requests, contact):
    try:
        standing_request = standings_requests[contact.eve_entity_id]
        user = standing_request.user
        main = user.profile.main_character
    except (KeyError, AttributeError, ObjectDoesNotExist):
        main_character_name = state_name = main_character_html = "-"
    else:
        main_character_name = main.character_name if main else "-"
        main_character_ticker = main.corporation_ticker if main else ""
        main_character_icon_url = main.portrait_url(DEFAULT_ICON_SIZE) if main else "-"
        if main_character_name:
            main_character_html = label_with_icon(
                main_character_icon_url,
                f"[{main_character_ticker}] {main_character_name}",
            )
        else:
            main_character_html = ""
        state_name = user.profile.state.name
    return main_character_name, main_character_html, state_name


@login_required
@permission_required("standingsrequests.request_standings")
@cache_page(SR_PAGE_CACHE_SECONDS)
def alliance_standings_data(request):  # noqa: ARG001
    """Return standings of alliances as JSON."""
    try:
        contacts = ContactSet.objects.latest()
    except ContactSet.DoesNotExist:
        return JsonResponse({"data": []})

    alliances_data = []
    for contact in (
        contacts.contacts.filter_alliances()
        .select_related("eve_entity")
        .prefetch_related("labels")
        .order_by("eve_entity__name")
    ):
        alliance_html = label_with_icon(
            contact.eve_entity.icon_url(DEFAULT_ICON_SIZE), contact.eve_entity.name
        )
        alliances_data.append(
            {
                "alliance_id": contact.eve_entity_id,
                "alliance_html": {
                    "display": alliance_html,
                    "sort": contact.eve_entity.name,
                },
                "standing": contact.standing,
                "labels_str": escape(", ".join(contact.labels_sorted)),
            }
        )
    return JsonResponse({"data": alliances_data})
