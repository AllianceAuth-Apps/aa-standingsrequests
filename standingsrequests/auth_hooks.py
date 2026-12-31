"""Hooks for integrating Standings Requests into Alliance Auth."""

import logging

from django.utils.translation import gettext_lazy as _

from allianceauth import hooks
from allianceauth.services.hooks import MenuItemHook, ServicesHook, UrlHook

from standingsrequests import __title__, urls
from standingsrequests.models import StandingRequest, StandingRevocation
from standingsrequests.urls import urlpatterns

logger = logging.getLogger(__name__)


class StandingsRequestService(ServicesHook):
    """Service which removes the requests of users who lost access."""

    def __init__(self):
        """Initialize the service."""
        ServicesHook.__init__(self)
        self.name = "standingsrequests"
        self.urlpatterns = urlpatterns
        self.access_perm = StandingRequest.REQUEST_PERMISSION_NAME

    def delete_user(self, user, notify_user=False):  # noqa: ARG002
        """Delete all standing requests of a user."""
        logger.debug("Deleting user %s standings", user)
        StandingRequest.objects.filter(user=user).delete()

    def validate_user(self, user):
        """Delete the standing requests of a user who lost access."""
        logger.debug("Validating user %s standings", user)
        if not self.service_active_for_user(user):
            self.delete_user(user)

    def service_active_for_user(self, user):
        """Report whether a user has access to the service."""
        return user.has_perm(self.access_perm)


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
