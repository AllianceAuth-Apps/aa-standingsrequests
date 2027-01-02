"""Signal handlers for Standings Requests."""

import logging

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

from allianceauth.authentication.models import CharacterOwnership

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
