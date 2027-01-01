"""Command for creating standing requests for alts with standing in-game."""

from django.core.management.base import BaseCommand, CommandError

from standingsrequests.models import ContactSet


def get_input(text):
    """wrapped input to enable unit testing / patching"""
    return input(text)


class Command(BaseCommand):
    """Create standing requests for alts, which already have standing in-game."""

    help = "Create standing request for alts with standing in game"

    def _create_requests(self):
        try:
            contact_set = ContactSet.objects.latest()
        except ContactSet.DoesNotExist as ex:
            raise CommandError("No contacts have been loaded yet.") from ex

        created_counter = contact_set.generate_standing_requests_for_blue_alts()
        self.stdout.write(f"Created a total of {created_counter} standing requests.")

    def handle(self, *args, **options):
        """Run the command after asking the user for confirmation."""
        self.stdout.write(
            "This command will automatically create accepted standings requests for "
            "alt characters on Auth that already have blue standing in-game."
        )
        user_input = get_input("Are you sure you want to proceed? (Y/n)?")
        if user_input == "Y":
            self.stdout.write("Starting update. Please stand by.")
            self._create_requests()
            self.stdout.write(self.style.SUCCESS("Process completed!"))
        else:
            self.stdout.write(self.style.WARNING("Aborted"))
