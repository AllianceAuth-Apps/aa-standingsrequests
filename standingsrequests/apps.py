"""Django app configuration for Standings Requests."""

from django.apps import AppConfig

from standingsrequests import __title__


class StandingsRequestsConfig(AppConfig):
    """App config for Standings Requests."""

    name = "standingsrequests"
    label = "standingsrequests"
    verbose_name = __title__
