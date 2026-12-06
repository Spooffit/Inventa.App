from datetime import datetime
from io import BytesIO, StringIO
from urllib.parse import unquote

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from docx import Document
from openpyxl import load_workbook

from . import documents, models, roles, services


DOCX_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
XLSX_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


def url(name, *args):
    return reverse(f"inventory:{name}", args=args)


class DocumentDownloadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_roles", stdout=StringIO())
        cls.specialist = cls.user(
            "specialist", roles.SPECIALIST, "Иван", "Орлов"
        )
        cls.employee = cls.user(
            "employee", roles.EMPLOYEE, "Анна", "Кузнецова"
        )
        cls.colleague = cls.user("colleague", roles.EMPLOYEE)
        cls.admin = cls.user("administrator", roles.ADMINISTRATOR, staff=True)

        department = models.Department.objects.create(code="IT", name="ИТ")
        cls.storage = models.Location.objects.create(
            department=department, code="STORE", name="Склад & <А>"
        )
        cls.office = models.Location.objects.create(
            department=department, code="OFF", name="Кабинет 7"
        )
        category = models.EquipmentCategory.objects.create(name="Ноутбуки")
        model = models.EquipmentModel.objects.create(
            category=category, manufacturer="Inventa", name="Notebook"
        )
        cls.equipment = services.register_equipment(
            actor=cls.specialist, inventory_number="0001",
            name="Ноутбук & <экран>", serial_number="SN-1",
            model_id=model.pk, location_id=cls.storage.pk,
        )
        registration = models.EquipmentOperation.objects.get(
            equipment=cls.equipment, kind=models.OperationKind.REGISTER
        )
        cls.registration_pk = registration.pk
        request = services.submit_issue_request(
            actor=cls.employee, model_id=model.pk, subject="Выдать ноутбук"
        )
        cls.issue = services.issue_equipment(
            actor=cls.specialist, request_id=request.pk,
            equipment_id=cls.equipment.pk, destination_id=cls.office.pk,
        )
        request = services.submit_return_request(
            actor=cls.employee, equipment_id=cls.equipment.pk,
            subject="Возврат",
        )
        cls.returned = services.return_equipment(
            actor=cls.specialist, request_id=request.pk,
            destination_id=cls.storage.pk,
        )
        second = services.register_equipment(
            actor=cls.specialist, inventory_number="0002",
            name="Запасной ноутбук",
            model_id=model.pk, location_id=cls.storage.pk,
        )
        cls.inventory = services.open_inventory(
            actor=cls.specialist, location_id=cls.storage.pk,
            title="Сверка оборудования", note="Плановая проверка",
        )
        inventory_id = cls.inventory.pk
        for equipment, result, note in (
            (cls.equipment, models.InventoryResult.FOUND, "=1+1"),
            (
                second, models.InventoryResult.MISSING,
                "Нет на месте & <запись>",
            ),
        ):
            item = cls.inventory.inventoryitem_set.get(equipment=equipment)
            services.record_inventory_result(
                actor=cls.specialist, inventory_id=inventory_id,
                item_id=item.pk, result=result, note=note,
            )
        cls.inventory = services.close_inventory(
            actor=cls.specialist, inventory_id=inventory_id
        )
        cls.open_inventory = services.open_inventory(
            actor=cls.specialist, location_id=cls.storage.pk,
            title="Проверяется",
        )

    @staticmethod
    def user(username, role, first="", last="", *, staff=False):
        user = get_user_model().objects.create_user(
            username, first_name=first, last_name=last, is_staff=staff,
        )
        user.groups.add(Group.objects.get(name=role))
        return user

    def attachment(self, endpoint, expected_type, extension):
        response = self.client.get(endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], expected_type)
        disposition = unquote(response.headers["Content-Disposition"])
        self.assertTrue(disposition.startswith("attachment;"))
        self.assertIn(extension, disposition)
        self.assertIn("no-store", response.headers["Cache-Control"])
        return BytesIO(b"".join(response.streaming_content))

    def test_issue_and_return_docx_contain_the_conducted_operation(self):
        for actor, route in (
            (self.employee, "employee-act-download"),
            (self.specialist, "staff-act-download"),
        ):
            self.client.force_login(actor)
            for entry, label, before, after in (
                (self.issue, "Выдача", "Склад & <А>", "Кабинет 7"),
                (self.returned, "Возврат", "Кабинет 7", "Склад & <А>"),
            ):
                with self.subTest(role=actor.username, operation=label):
                    stream = self.attachment(
                        url(route, entry.pk), DOCX_TYPE, ".docx"
                    )
                    document = Document(stream)
                    text = "\n".join(
                        [paragraph.text for paragraph in document.paragraphs]
                        + [cell.text for table in document.tables
                           for row in table.rows for cell in row.cells]
                    )
                    self.assertIn(f"№ {entry.pk}", text)
                    self.assertIn(label, text)
                    self.assertIn("0001", text)
                    self.assertIn("Ноутбук & <экран>", text)
                    self.assertIn("SN-1", text)
                    self.assertIn(before, text)
                    self.assertIn(after, text)
                    self.assertLess(text.index(before), text.index(after))
                    self.assertIn("Анна Кузнецова", text)
                    self.assertIn("Иван Орлов", text)
                    self.assertIn(
                        timezone.localtime(entry.performed_at).strftime(
                            "%d.%m.%Y %H:%M"
                        ),
                        text,
                    )
                    self.assertNotIn("{{", text)

    def test_docx_urls_preserve_role_ownership_and_operation_scope(self):
        staff = url("staff-act-download", self.issue.pk)
        own = url("employee-act-download", self.issue.pk)
        self.assertEqual(self.client.get(staff).status_code, 302)
        self.client.force_login(self.colleague)
        self.assertEqual(self.client.get(own).status_code, 404)
        self.assertEqual(self.client.get(staff).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(staff).status_code, 403)
        self.client.force_login(self.specialist)
        self.assertEqual(self.client.get(own).status_code, 403)
        self.assertEqual(
            self.client.get(
                url("staff-act-download", self.registration_pk)
            ).status_code,
            404,
        )
        self.assertEqual(self.client.post(staff).status_code, 405)

    def test_xlsx_uses_closed_snapshot_and_text_stays_text(self):
        models.Equipment.objects.filter(pk=self.equipment.pk).update(
            name="Название после закрытия"
        )
        self.client.force_login(self.specialist)
        endpoint = url("staff-inventory-download", self.inventory.pk)
        with self.attachment(endpoint, XLSX_TYPE, ".xlsx") as stream:
            workbook = load_workbook(stream)
        sheet = workbook["Ведомость"]
        self.assertEqual(
            sheet["A1"].value,
            f"Инвентаризационная ведомость № {self.inventory.pk}",
        )
        self.assertEqual(sheet["B2"].value, self.inventory.title)
        self.assertEqual(sheet["B3"].value, self.storage.name)
        self.assertIsInstance(sheet["D5"].value, datetime)
        self.assertEqual(sheet["D5"].number_format, "dd.mm.yyyy hh:mm")
        self.assertEqual(
            [sheet.cell(8, column).value for column in (2, 4, 6)], [2, 1, 1]
        )
        rows = list(sheet.iter_rows(min_row=11, max_col=6, values_only=True))
        self.assertEqual(rows[0][:5], (
            "0001", "Ноутбук & <экран>", "В наличии", "=1+1", "Иван Орлов",
        ))
        self.assertEqual(rows[1][:5], (
            "0002", "Запасной ноутбук", "Не найдено",
            "Нет на месте & <запись>", "Иван Орлов",
        ))
        self.assertIsInstance(rows[0][5], datetime)
        self.assertEqual(sheet["F11"].number_format, "dd.mm.yyyy hh:mm")
        for column in ("A11", "D11"):
            self.assertEqual(sheet[column].data_type, "s")
        self.assertFalse(any(
            cell.data_type == "f" for row in sheet.iter_rows() for cell in row
        ))
        workbook.close()

    def test_xlsx_is_available_only_to_specialist_for_closed_inventory(self):
        closed = url("staff-inventory-download", self.inventory.pk)
        opened = url("staff-inventory-download", self.open_inventory.pk)
        self.assertEqual(self.client.get(closed).status_code, 302)
        for actor in (self.employee, self.admin):
            with self.subTest(actor=actor.username):
                self.client.force_login(actor)
                self.assertEqual(self.client.get(closed).status_code, 403)
        self.client.force_login(self.specialist)
        self.assertEqual(self.client.get(opened).status_code, 404)
        self.assertEqual(self.client.post(closed).status_code, 405)
        self.assertContains(
            self.client.get(url("staff-inventory", self.inventory.pk)), closed
        )
        self.assertNotContains(
            self.client.get(url("staff-inventory", self.open_inventory.pk)),
            opened,
        )

    def test_act_download_links_are_in_each_workspace(self):
        for actor, page, preview, route in (
            (
                self.employee, "employee-acts", "employee-act",
                "employee-act-download",
            ),
            (
                self.specialist, "staff-journal", "staff-act",
                "staff-act-download",
            ),
        ):
            with self.subTest(actor=actor.username):
                self.client.force_login(actor)
                download = url(route, self.issue.pk)
                self.assertContains(self.client.get(url(page)), download)
                self.assertContains(
                    self.client.get(url(preview, self.issue.pk)), download
                )
