import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.accounts.models import Role


class Command(BaseCommand):
    help = (
        "Create the initial administrator from DJANGO_ADMIN_USERNAME / DJANGO_ADMIN_EMAIL / "
        "DJANGO_ADMIN_PASSWORD if no administrator exists yet. Safe to run on every start."
    )

    def handle(self, *args, **options):
        User = get_user_model()
        username = os.environ.get("DJANGO_ADMIN_USERNAME")
        email = os.environ.get("DJANGO_ADMIN_EMAIL")
        password = os.environ.get("DJANGO_ADMIN_PASSWORD")
        if User.objects.filter(role=Role.ADMIN).exists():
            self.stdout.write("Administrator already exists; nothing to do.")
            return
        if not (username and email and password):
            self.stdout.write(self.style.WARNING("No administrator exists and DJANGO_ADMIN_* is not set; skipping."))
            return
        User.objects.create_superuser(username=username, email=email, password=password)
        self.stdout.write(self.style.SUCCESS(f"Created administrator '{username}'."))
