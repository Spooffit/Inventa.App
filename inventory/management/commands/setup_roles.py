from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from inventory.roles import ROLE_PERMISSIONS


class Command(BaseCommand):
    help = "Создаёт группы Inventa и устанавливает согласованные наборы прав."

    @transaction.atomic
    def handle(self, *args, **options):
        permissions = {
            f"{perm.content_type.app_label}.{perm.codename}": perm
            for perm in Permission.objects.select_related("content_type")
        }
        missing = set().union(*ROLE_PERMISSIONS.values()) - permissions.keys()
        if missing:
            raise CommandError(
                "Сначала выполните migrate. Отсутствуют права: "
                + ", ".join(sorted(missing))
            )
        for name, codes in ROLE_PERMISSIONS.items():
            group, _ = Group.objects.get_or_create(name=name)
            group.permissions.set(permissions[code] for code in codes)
        self.stdout.write(self.style.SUCCESS("Три группы Inventa настроены."))
