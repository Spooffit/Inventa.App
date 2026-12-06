import os
from io import BytesIO, StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from PIL import Image

from inventory import attachments, models, roles, services


DEPARTMENT_CODE = "DEMO"
DEPARTMENT_NAME = "Демонстрационное подразделение Inventa"
ACCOUNTS = (
    ("demo_admin", roles.ADMINISTRATOR, "INVENTA_DEMO_ADMIN_PASSWORD"),
    ("demo_specialist", roles.SPECIALIST, "INVENTA_DEMO_SPECIALIST_PASSWORD"),
    ("demo_employee", roles.EMPLOYEE, "INVENTA_DEMO_EMPLOYEE_PASSWORD"),
)


def create_demo_users():
    users = get_user_model().objects
    missing = [key for _, _, key in ACCOUNTS if not os.environ.get(key)]
    if missing:
        raise CommandError(
            "Задайте переменные окружения: " + ", ".join(missing)
        )
    existing = users.filter(
        username__in=[username for username, _, _ in ACCOUNTS]
    ).values_list("username", flat=True)
    if existing:
        raise CommandError(
            "Уже существуют учётные записи: " + ", ".join(sorted(existing))
        )

    call_command("setup_roles", stdout=StringIO())
    result = {}
    for username, role, key in ACCOUNTS:
        user = users.model(
            username=username, is_staff=role == roles.ADMINISTRATOR
        )
        password = os.environ[key]
        try:
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError(f"{key}: {' '.join(error.messages)}") from None
        user.set_password(password)
        user.save(force_insert=True)
        user.groups.add(Group.objects.get(name=role))
        result[role] = user
    return result


def seed_accounting(department, specialist, employee):
    storage = models.Location.objects.create(
        department=department, code="DEMO-STORE", name="Демо-склад"
    )
    office = models.Location.objects.create(
        department=department, code="DEMO-OFFICE", name="Демо-кабинет"
    )
    category = models.EquipmentCategory.objects.create(
        name="Демо-оборудование"
    )
    notebook, monitor, printer = (
        services.register_equipment(
            actor=specialist, inventory_number=number, name=name,
            model_id=models.EquipmentModel.objects.create(
                category=category, manufacturer="Inventa Demo", name=model,
            ).pk,
            location_id=storage.pk,
        )
        for number, name, model in (
            ("DEMO-001", "Рабочий ноутбук", "Notebook 14"),
            ("DEMO-002", "Монитор", "Display 24"),
            ("DEMO-003", "Принтер", "Printer A4"),
        )
    )

    for equipment in (notebook, monitor):
        request = services.submit_issue_request(
            actor=employee, model_id=equipment.model_id,
            subject=f"Выдать: {equipment.name}",
        )
        services.issue_equipment(
            actor=specialist, request_id=request.pk, equipment_id=equipment.pk,
            destination_id=office.pk,
        )
    request = services.submit_return_request(
        actor=employee, equipment_id=monitor.pk, subject="Вернуть монитор"
    )
    services.return_equipment(
        actor=specialist, request_id=request.pk, destination_id=office.pk,
    )
    services.move_equipment(
        actor=specialist, equipment_id=monitor.pk, destination_id=storage.pk,
    )
    services.retire_equipment(
        actor=specialist, equipment_id=printer.pk,
        reason="Окончание срока эксплуатации",
    )
    services.submit_issue_request(
        actor=employee, model_id=monitor.model_id,
        subject="Получить монитор для второго рабочего места",
    )

    inventory = services.open_inventory(
        actor=specialist, location_id=storage.pk, title="Демо-сверка склада"
    )
    for item in inventory.inventoryitem_set.all():
        services.record_inventory_result(
            actor=specialist, inventory_id=inventory.pk, item_id=item.pk,
            result=models.InventoryResult.FOUND,
        )
    services.close_inventory(actor=specialist, inventory_id=inventory.pk)
    return notebook


def seed_attachment(notebook, specialist):
    source = Path(models.__file__).parent / "static/inventory/equipment.webp"
    with Image.open(source) as image, BytesIO() as thumbnail:
        image.thumbnail((600, 400))
        image.convert("RGB").save(thumbnail, format="JPEG")
        attachments.save_attachment(
            equipment=notebook, uploaded_by=specialist,
            uploaded_file=ContentFile(
                thumbnail.getvalue(), name="Фото для карточки.jpg",
            ),
        )


class Command(BaseCommand):
    help = "Заполняет базу вымышленными данными и создаёт три демо-аккаунта."
    requires_migrations_checks = True

    @transaction.atomic
    def handle(self, *args, **options):
        department, created = models.Department.objects.get_or_create(
            code=DEPARTMENT_CODE, defaults={"name": DEPARTMENT_NAME},
        )
        if not created:
            if department.name != DEPARTMENT_NAME:
                raise CommandError("Код подразделения DEMO уже используется.")
            self.stdout.write("Демонстрационные данные уже загружены.")
            return

        users = create_demo_users()
        specialist = users[roles.SPECIALIST]
        notebook = seed_accounting(
            department, specialist, users[roles.EMPLOYEE]
        )
        seed_attachment(notebook, specialist)
        models.FeedbackMessage.objects.bulk_create([
            models.FeedbackMessage(
                subject="Уточнение по выдаче", sender_name="Демо-посетитель",
                email="visitor@example.com",
                message="Где можно скачать акт выдачи оборудования?",
            ),
            models.FeedbackMessage(
                subject="Место хранения", sender_name="Демо-посетитель",
                email="visitor@example.com",
                message="Как посмотреть место хранения оборудования?",
            ),
        ])
        self.stdout.write(self.style.SUCCESS(
            "Демонстрационные данные загружены. Учётные записи: "
            "demo_admin, demo_specialist, demo_employee."
        ))
