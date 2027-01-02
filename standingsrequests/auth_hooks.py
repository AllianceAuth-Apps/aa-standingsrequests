"""Hooks for integrating Standings Requests into Alliance Auth."""

import logging

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

from allianceauth import hooks
from allianceauth.authentication.models import CharacterOwnership
from allianceauth.services.hooks import MenuItemHook, ServicesHook, UrlHook

from standingsrequests import __title__, urls
from standingsrequests.models import (
    AbstractStandingsRequest,
    StandingRequest,
    StandingRevocation,
)

logger = logging.getLogger(__name__)


class StandingsRequestService(ServicesHook):
    """Service which removes the requests of users who lost access."""

    def __init__(self):
        """Initialize the service."""
        ServicesHook.__init__(self)
        self.name = "standingsrequests"
        self.access_perm = StandingRequest.REQUEST_PERMISSION_NAME

    def delete_user(self, user, notify_user=False):  # noqa: ARG002
        """Delete all standing requests of a user.

        Revocations are created without user, because Auth also calls this
        while the user is being deleted.
        """
        self._delete_if_main_exists(user, revocation_user=None)

    def validate_user(self, user):
        """Delete the standing requests of a user who lost access."""
        logger.debug("Validating user %s standings", user)
        if not self.service_active_for_user(user):
            self._delete_if_main_exists(user, revocation_user=user)

    def _delete_if_main_exists(self, user, revocation_user):
        """Delete requests, except when the user has no main character.

        The main might just be moving to another user, whom Auth stores later.
        These requests are left to the periodic validation.
        """
        if user.profile.main_character:
            _delete_requests(user, revocation_user=revocation_user)

    def service_active_for_user(self, user):
        """Report whether a user has access to the service."""
        return user.has_perm(self.access_perm)


def _delete_requests(user, revocation_user):
    if not StandingRequest.objects.filter(user=user).exists():
        return

    logger.debug("Deleting user %s standings", user)
    for standing_request in StandingRequest.objects.filter(user=user):
        standing_request.delete(
            reason=StandingRevocation.Reason.LOST_PERMISSION,
            revocation_user=revocation_user,
        )


@receiver(post_save, sender=CharacterOwnership)
def update_requests_when_owner_changed(instance, **kwargs):
    """Assign requests for a character to its new owner.

    Runs after the commit, so that problems don't affect Auth.
    """

    def update_owners():
        character_id = instance.character.character_id
        if not AbstractStandingsRequest.objects.filter(
            contact_id=character_id
        ).exists():
            return

        for model in (StandingRequest, StandingRevocation):
            requests = model.objects.filter_characters().filter(contact_id=character_id)
            requests.exclude(user=instance.user).update(user=instance.user)

    transaction.on_commit(update_owners, robust=True)


@receiver(pre_delete, sender=User)
def delete_requests_of_deleted_user(instance, **kwargs):
    """Delete the requests of a user, before the user is deleted."""
    _delete_requests(instance, revocation_user=None)


@hooks.register("services_hook")
def register_service():
    """Register the service."""
    return StandingsRequestService()


class StandingsRequestMenuItem(MenuItemHook):
    """Menu item, which shows the number of pending requests to managers."""

    def __init__(self):
        """Initialize the menu item."""
        MenuItemHook.__init__(
            self,
            _(__title__),
            "fas fa-plus-square fa-fw grayiconecolor",
            "standingsrequests:index",
        )

    def render(self, request):
        """Render the menu item or return an empty string without access."""
        if request.user.has_perm("standingsrequests.affect_standings"):
            app_count = (
                StandingRequest.objects.pending_requests().count()
                + StandingRevocation.objects.pending_requests().count()
            )
            self.count = app_count if app_count and app_count > 0 else None
        if request.user.has_perm(StandingRequest.REQUEST_PERMISSION_NAME):
            return MenuItemHook.render(self, request)
        return ""


@hooks.register("menu_item_hook")
def register_menu():
    """Register the menu item."""
    return StandingsRequestMenuItem()


@hooks.register("url_hook")
def register_urls():
    """Register the URLs."""
    return UrlHook(urls, "standingsrequests", r"^standingsrequests/")
