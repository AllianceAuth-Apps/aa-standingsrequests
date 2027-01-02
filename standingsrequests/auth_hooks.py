"""Hooks for integrating Standings Requests into Alliance Auth."""

import logging

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

from allianceauth import hooks
from allianceauth.authentication.models import CharacterOwnership
from allianceauth.services.hooks import MenuItemHook, UrlHook

from standingsrequests import __title__, urls
from standingsrequests.models import (
    AbstractStandingsRequest,
    StandingRequest,
    StandingRevocation,
)

logger = logging.getLogger(__name__)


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
    """Delete the requests of a user and create revocations.

    The cascade would delete the requests without creating revocations.
    """
    if not StandingRequest.objects.filter(user=instance).exists():
        return

    logger.debug("Deleting standing requests of user %s", instance)
    for standing_request in StandingRequest.objects.filter(user=instance):
        standing_request.delete(
            reason=StandingRevocation.Reason.LOST_PERMISSION, revocation_user=None
        )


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
