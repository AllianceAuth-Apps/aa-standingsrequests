"""Django app configuration for Standings Requests."""

from django.apps import AppConfig

from standingsrequests import __title__, __version__


class StandingsRequestsConfig(AppConfig):
    """App config for Standings Requests."""

    name = "standingsrequests"
    label = "standingsrequests"
    verbose_name = f"{__title__} v{__version__}"
