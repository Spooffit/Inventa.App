from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from . import models
from .models import Equipment


class SchemaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model()
        cls.specialist = user.objects.create_user(username="specialist")
        cls.employee = user.objects.create_user(username="employee")
        category = models.EquipmentCategory.objects.create(name="Ноутбуки")
        cls.model = models.EquipmentModel.objects.create(
            category=category, manufacturer="Inventa", name="Notebook"
        )
        cls.department = models.Department.objects.create(
            code=" ops ", name="ИТ"
        )
        cls.storage = models.Location.objects.create(
            department=cls.department, code=" store ", name="Склад"
        )
        cls.office = models.Location.objects.create(
            department=cls.department, code="OFFICE", name="Кабинет"
        )
        cls.equipment = models.Equipment.objects.create(
            inventory_number=" it-1 ",
            name="Ноутбук",
            model=cls.model,
            location=cls.storage,
        )

    def assert_rejected(self, model, constraint=None, /, **fields):
        with self.assertRaises(IntegrityError) as error, transaction.atomic():
            model.objects.create(**fields)
        if constraint:
            actual = error.exception.__cause__.diag.constraint_name
            self.assertEqual(actual, constraint)

    def request_fields(self, **overrides):
        return {
            "subject": "Выдать ноутбук",
            "kind": "issue",
            "requested_model": self.model,
            "requested_by": self.employee,
        } | overrides

    def operation_fields(self, **overrides):
        return {
            "equipment": self.equipment,
            "kind": "register",
            "performed_by": self.specialist,
            "to_location": self.storage,
        } | overrides

    def inventory_fields(self, **overrides):
        return {
            "title": "Сверка оборудования",
            "location": self.storage,
            "opened_by": self.specialist,
        } | overrides

    def test_application_tables(self):
        tables = {
            model._meta.db_table
            for model in Equipment._meta.app_config.get_models()
        }
        self.assertEqual(
            tables,
            {
                "equipment_categories", "equipment_models", "departments",
                "locations", "equipment", "equipment_requests",
                "equipment_operations", "inventories", "inventory_items",
                "equipment_attachments", "feedback_messages",
            },
        )
        self.assertTrue(tables <= set(connection.introspection.table_names()))

    def test_codes_are_canonical_and_unique(self):
        for record, field, expected in (
            (self.department, "code", "OPS"),
            (self.storage, "code", "STORE"),
            (self.equipment, "inventory_number", "IT-1"),
        ):
            with self.subTest(field=field):
                record.refresh_from_db()
                self.assertEqual(getattr(record, field), expected)
        self.assert_rejected(
            models.Equipment,
            inventory_number=" it-1 ",
            name="Повтор",
            model=self.model,
            location=self.storage,
        )
        models.Department.objects.bulk_create(
            [models.Department(code=" hr ", name="Кадры")]
        )
        department = models.Department.objects.get(name="Кадры")
        self.assertEqual(department.code, "HR")

    def test_catalog_constraints_and_protected_reference(self):
        self.assert_rejected(
            models.EquipmentCategory, "category_name_filled", name=" \t"
        )
        self.assert_rejected(
            models.Location, "location_department_code_unique",
            department=self.department, code=" store ", name="Повтор",
        )
        with self.assertRaises(ProtectedError):
            self.storage.delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.Location.objects.create(
                department_id=999_999, code="ORPHAN", name="Без подразделения"
            )
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_equipment_status_requires_consistent_assignment(self):
        defaults = {
            "inventory_number": "IT-2",
            "name": "Ноутбук",
            "model": self.model,
            "location": self.storage,
        }
        for state in (
            {"status": "issued"},
            {"status": "stored", "assigned_to": self.employee},
            {"status": "retired", "assigned_to": self.employee},
            {"status": "unknown"},
        ):
            with self.subTest(state=state):
                self.assert_rejected(
                    models.Equipment, "equipment_assignment_valid",
                    **defaults, **state,
                )
        self.assert_rejected(
            models.Equipment, "equipment_condition_valid",
            **defaults, condition="bad",
        )
        models.Equipment.objects.create(
            **defaults, status="issued", assigned_to=self.employee
        )

    def test_requests_require_one_target_and_valid_decision(self):
        self.assert_rejected(
            models.EquipmentRequest, "request_target_valid",
            **self.request_fields(equipment=self.equipment),
        )
        self.assert_rejected(
            models.EquipmentRequest, "request_decision_valid",
            **self.request_fields(status="fulfilled"),
        )
        self.assert_rejected(
            models.EquipmentRequest, "request_decision_valid",
            **self.request_fields(
                decided_by=self.specialist, decided_at=timezone.now()
            ),
        )
        decision = {
            "status": "rejected",
            "decided_by": self.specialist,
            "decided_at": timezone.now(),
        }
        for note in (None, "\t  "):
            self.assert_rejected(
                models.EquipmentRequest, "request_rejection_note_required",
                **self.request_fields(**decision, decision_note=note),
            )
        models.EquipmentRequest.objects.create(
            **self.request_fields(
                **decision, decision_note="Нет свободной единицы"
            )
        )

    def test_only_one_pending_return_per_unit(self):
        fields = self.request_fields(
            kind="return", requested_model=None, equipment=self.equipment
        )
        first = models.EquipmentRequest.objects.create(**fields)
        self.assert_rejected(
            models.EquipmentRequest, "one_pending_return_per_equipment",
            **fields,
        )
        first.status = "rejected"
        first.decided_by = self.specialist
        first.decided_at = timezone.now()
        first.decision_note = "Заявка требует уточнения"
        first.save()
        models.EquipmentRequest.objects.create(**fields)

    def test_registration_and_request_operations_are_unique(self):
        models.EquipmentOperation.objects.create(**self.operation_fields())
        self.assert_rejected(
            models.EquipmentOperation, "one_registration_per_equipment",
            **self.operation_fields(),
        )
        request = models.EquipmentRequest.objects.create(
            **self.request_fields()
        )
        issue = self.operation_fields(
            kind="issue", request=request, from_location=self.storage,
            to_assignee=self.employee,
        )
        models.EquipmentOperation.objects.create(**issue)
        self.assert_rejected(models.EquipmentOperation, **issue)
        self.assert_rejected(
            models.EquipmentOperation, "operation_shape_valid",
            **(issue | {"request": None}),
        )

    def test_move_assignment_and_retirement_reason(self):
        move = self.operation_fields(
            kind="move", from_location=self.storage, to_location=self.office
        )
        models.EquipmentOperation.objects.create(**move)
        models.EquipmentOperation.objects.create(
            **move, from_assignee=self.employee, to_assignee=self.employee
        )
        for invalid in (
            {"to_location": self.storage},
            {"from_assignee": self.employee},
            {"to_assignee": self.employee},
            {"from_assignee": self.employee, "to_assignee": self.specialist},
        ):
            with self.subTest(invalid=invalid):
                self.assert_rejected(
                    models.EquipmentOperation, "operation_shape_valid",
                    **(move | invalid),
                )
        retirement = self.operation_fields(
            kind="retire", from_location=self.storage, to_location=None
        )
        for reason in (None, " \t"):
            self.assert_rejected(
                models.EquipmentOperation,
                "operation_retirement_reason_required",
                **retirement, reason=reason,
            )
        models.EquipmentOperation.objects.create(**retirement, reason="Износ")

    def test_return_preserves_previous_assignee(self):
        request = models.EquipmentRequest.objects.create(
            **self.request_fields(
                kind="return", requested_model=None, equipment=self.equipment
            )
        )
        fields = self.operation_fields(
            kind="return", request=request, from_location=self.office
        )
        self.assert_rejected(
            models.EquipmentOperation, "operation_shape_valid", **fields
        )
        models.EquipmentOperation.objects.create(
            **fields, from_assignee=self.employee
        )

    def test_only_one_open_inventory_and_valid_closing_metadata(self):
        open_inventory = models.Inventory.objects.create(
            **self.inventory_fields()
        )
        self.assert_rejected(
            models.Inventory, "one_open_inventory_per_location",
            **self.inventory_fields(),
        )
        self.assert_rejected(
            models.Inventory, "inventory_closure_valid",
            **self.inventory_fields(
                status="closed", opened_at=timezone.now(),
                closed_by=self.specialist,
                closed_at=timezone.now() - timedelta(days=1),
            ),
        )
        open_inventory.status = "closed"
        open_inventory.closed_at = timezone.now()
        open_inventory.closed_by = self.specialist
        open_inventory.save()
        models.Inventory.objects.create(**self.inventory_fields())

    def test_inventory_item_has_unique_unit_and_valid_check_metadata(self):
        inventory = models.Inventory.objects.create(**self.inventory_fields())
        fields = {
            "inventory": inventory,
            "equipment": self.equipment,
            "inventory_number_at_open": "IT-1",
            "equipment_name_at_open": self.equipment.name,
        }
        self.assert_rejected(
            models.InventoryItem, "inventory_item_check_valid",
            **fields, result="found",
        )
        models.InventoryItem.objects.create(
            **fields,
            result="found",
            checked_by=self.specialist,
            checked_at=timezone.now(),
        )
        self.assert_rejected(
            models.InventoryItem, "inventory_equipment_unique", **fields
        )

    def test_attachment_size_and_content_type(self):
        fields = {
            "equipment": self.equipment,
            "original_name": "photo.png",
            "uploaded_by": self.specialist,
        }
        for kind, content in (
            ("image/png", b""),
            ("image/png", b"x" * (2 * 1024 * 1024 + 1)),
            ("text/plain", b"x"),
        ):
            with self.subTest(kind=kind, size=len(content)):
                self.assert_rejected(
                    models.EquipmentAttachment, "attachment_content_valid",
                    **fields, content_type=kind, content=content,
                )
        models.EquipmentAttachment.objects.create(
            **fields, content_type="image/png",
            content=b"x" * (2 * 1024 * 1024),
        )

    def test_feedback_requires_matching_handling_metadata(self):
        fields = {
            "subject": "Уточнение",
            "sender_name": "Посетитель",
            "email": "visitor@example.test",
            "message": "Содержание обращения",
        }
        models.FeedbackMessage.objects.create(**fields)
        self.assert_rejected(
            models.FeedbackMessage, "feedback_handling_valid",
            **fields, status="archived",
        )
        models.FeedbackMessage.objects.create(
            **fields, status="archived",
            handled_by=self.specialist, handled_at=timezone.now(),
        )
