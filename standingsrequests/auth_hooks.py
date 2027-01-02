"""Hooks for integrating Standings Requests into Alliance Auth."""

from django.utils.translation import gettext_lazy as _

from allianceauth import hooks
from allianceauth.services.hooks import MenuItemHook, UrlHook

from standingsrequests import __title__, urls
from standingsrequests.models import StandingRequest, StandingRevocation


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
