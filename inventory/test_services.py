from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Event
from time import monotonic
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, connections, transaction
from django.test import TestCase, TransactionTestCase

from . import models, services


STAFF_PERMISSIONS = (
    "add_equipment",
    "change_equipment",
    "change_equipmentrequest",
    "view_equipmentoperation",
    "add_inventory",
    "change_inventory",
    "change_inventoryitem",
)
EMPLOYEE_PERMISSIONS = ("add_equipmentrequest", "view_equipmentoperation")


def create_user(username, permissions=()):
    user = get_user_model().objects.create_user(username=username)
    user.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="inventory", codename__in=permissions
        )
    )
    return user


def issue_fields(accounting, request, equipment):
    return {
        "actor": accounting.specialist,
        "request_id": request.pk,
        "equipment_id": equipment.pk,
        "destination_id": accounting.office.pk,
    }


class AccountingFixture:
    def create_fixture(self):
        self.specialist = create_user("specialist", STAFF_PERMISSIONS)
        self.employee = create_user("employee", EMPLOYEE_PERMISSIONS)
        self.colleague = create_user("colleague", EMPLOYEE_PERMISSIONS)
        self.category = models.EquipmentCategory.objects.create(
            name="Ноутбуки"
        )
        self.model = models.EquipmentModel.objects.create(
            category=self.category, manufacturer="Inventa", name="Notebook"
        )
        self.department = models.Department.objects.create(
            code="OPS", name="ИТ"
        )
        self.storage = models.Location.objects.create(
            department=self.department, code="STORE", name="Склад"
        )
        self.office = models.Location.objects.create(
            department=self.department, code="OFFICE", name="Кабинет"
        )

    def register(self, number=" it-1 ", **overrides):
        fields = {
            "actor": self.specialist,
            "inventory_number": number,
            "name": "Ноутбук",
            "model_id": self.model.pk,
            "location_id": self.storage.pk,
        }
        return services.register_equipment(**(fields | overrides))

    def submit_issue(self, actor=None):
        return services.submit_issue_request(
            actor=actor or self.employee,
            model_id=self.model.pk,
            subject="Выдать ноутбук",
        )

    def open_inventory(self, location=None):
        return services.open_inventory(
            actor=self.specialist,
            location_id=(location or self.storage).pk,
            title="Инвентаризация",
        )

    def assert_rule(self, code, action, **kwargs):
        with self.assertRaises(ValidationError) as failure:
            action(**kwargs)
        self.assertEqual(failure.exception.code, code)


class AccountingTests(AccountingFixture, TestCase):
    def setUp(self):
        self.create_fixture()

    def test_equipment_lifecycle_records_before_and_after(self):
        equipment = self.register()
        issue_request = self.submit_issue()
        issue = services.issue_equipment(
            **issue_fields(self, issue_request, equipment)
        )
        equipment.refresh_from_db()
        issue_request.refresh_from_db()
        self.assertEqual(equipment.status, models.EquipmentStatus.ISSUED)
        self.assertEqual(equipment.assigned_to, self.employee)
        self.assertEqual(issue_request.status, models.RequestStatus.FULFILLED)
        self.assertEqual(issue_request.decided_at, issue.performed_at)
        self.assertEqual(issue.request, issue_request)
        self.assertEqual(issue.from_location, self.storage)
        self.assertEqual(issue.to_location, self.office)
        self.assertIsNone(issue.from_assignee)
        self.assertEqual(issue.to_assignee, self.employee)
        self.assertEqual(issue.performed_by, self.specialist)

        move = services.move_equipment(
            actor=self.specialist,
            equipment_id=equipment.pk,
            destination_id=self.storage.pk,
        )
        equipment.refresh_from_db()
        self.assertEqual(equipment.status, models.EquipmentStatus.ISSUED)
        self.assertEqual(move.from_assignee, self.employee)
        self.assertEqual(move.to_assignee, self.employee)

        return_request = services.submit_return_request(
            actor=self.employee, equipment_id=equipment.pk, subject="Возврат"
        )
        returned = services.return_equipment(
            actor=self.specialist,
            request_id=return_request.pk,
            destination_id=self.office.pk,
        )
        return_request.refresh_from_db()
        self.assertEqual(return_request.status, models.RequestStatus.FULFILLED)
        self.assertEqual(returned.equipment, equipment)
        self.assertEqual(returned.from_assignee, self.employee)
        self.assertIsNone(returned.to_assignee)

        retired = services.retire_equipment(
            actor=self.specialist,
            equipment_id=equipment.pk,
            reason="  Износ  ",
        )
        equipment.refresh_from_db()
        self.assertEqual(equipment.inventory_number, "IT-1")
        self.assertEqual(equipment.status, models.EquipmentStatus.RETIRED)
        self.assertEqual(equipment.location, self.office)
        self.assertIsNone(equipment.assigned_to)
        self.assertIsNone(retired.to_location)
        self.assertEqual(retired.reason, "Износ")
        self.assertEqual(
            list(
                services.operation_history(
                    actor=self.specialist, equipment_id=equipment.pk
                ).values_list("kind", flat=True)
            ),
            ["retire", "return", "move", "issue", "register"],
        )

    def test_permissions_and_journal_visibility(self):
        equipment = self.register()
        request = self.submit_issue()
        fields = issue_fields(self, request, equipment)
        with self.assertRaises(PermissionDenied):
            services.issue_equipment(**(fields | {"actor": self.employee}))
        with self.assertRaises(PermissionDenied):
            self.register("IT-2", actor=self.employee)
        with self.assertRaises(PermissionDenied):
            self.open_inventory_as(self.employee)
        stranger = create_user("stranger")
        with self.assertRaises(PermissionDenied):
            self.submit_issue(stranger)
        with self.assertRaises(PermissionDenied):
            services.operation_history(actor=stranger)
        operation = services.issue_equipment(**fields)
        self.assertEqual(
            list(services.operation_history(actor=self.employee)), [operation]
        )
        self.assertFalse(
            services.operation_history(actor=self.colleague).exists()
        )

    def open_inventory_as(self, actor):
        return services.open_inventory(
            actor=actor, location_id=self.storage.pk, title="Проверка"
        )

    def test_registration_rejects_duplicate_number_and_inactive_catalog(self):
        self.register()
        self.assert_rule(
            "inventory_number_in_use", self.register, number="IT-1"
        )
        self.model.is_active = False
        self.model.save(update_fields=["is_active"])
        self.assert_rule("inactive_model", self.register, number="IT-2")
        self.assert_rule("inactive_model", self.submit_issue)
        self.assertEqual(models.Equipment.objects.count(), 1)
        self.assertEqual(models.EquipmentOperation.objects.count(), 1)

    def test_issue_checks_model_equipment_request_and_destination(self):
        wrong_model = models.EquipmentModel.objects.create(
            category=self.category, manufacturer="Inventa", name="Other"
        )
        wrong = self.register(model_id=wrong_model.pk)
        broken = self.register("IT-2", condition="needs_repair")
        available = self.register("IT-3")
        request = self.submit_issue()
        self.assert_rule(
            "wrong_model", services.issue_equipment,
            **issue_fields(self, request, wrong),
        )
        self.assert_rule(
            "equipment_unavailable", services.issue_equipment,
            **issue_fields(self, request, broken),
        )
        self.office.is_active = False
        self.office.save(update_fields=["is_active"])
        self.assert_rule(
            "inactive_location", services.issue_equipment,
            **issue_fields(self, request, available),
        )
        self.assert_rule(
            "invalid_request_kind", services.return_equipment,
            actor=self.specialist, request_id=request.pk,
            destination_id=self.storage.pk,
        )
        request.refresh_from_db()
        self.assertEqual(request.status, models.RequestStatus.PENDING)
        self.assertFalse(models.EquipmentOperation.objects.filter(
            kind=models.OperationKind.ISSUE
        ).exists())

    def test_return_requires_current_owner_and_one_pending_request(self):
        equipment = self.register()
        issue = self.submit_issue()
        services.issue_equipment(**issue_fields(self, issue, equipment))
        fields = {"equipment_id": equipment.pk, "subject": "Возврат"}
        self.assert_rule(
            "not_assigned", services.submit_return_request,
            actor=self.colleague, **fields,
        )
        request = services.submit_return_request(actor=self.employee, **fields)
        self.assert_rule(
            "return_pending", services.submit_return_request,
            actor=self.employee, **fields,
        )
        models.Equipment.objects.filter(pk=equipment.pk).update(
            assigned_to=self.colleague
        )
        self.assert_rule(
            "not_assigned", services.return_equipment, actor=self.specialist,
            request_id=request.pk, destination_id=self.storage.pk,
        )
        request.refresh_from_db()
        self.assertEqual(request.status, models.RequestStatus.PENDING)

    def test_rejection_requires_reason_and_prevents_later_execution(self):
        equipment = self.register()
        request = self.submit_issue()
        args = {"actor": self.specialist, "request_id": request.pk}
        self.assert_rule(
            "rejection_reason_required", services.reject_request,
            **args, reason=" \t ",
        )
        rejected = services.reject_request(**args, reason="  Нет потребности ")
        self.assertEqual(rejected.status, models.RequestStatus.REJECTED)
        self.assertEqual(rejected.decided_by, self.specialist)
        self.assertEqual(rejected.decision_note, "Нет потребности")
        self.assert_rule(
            "request_closed", services.issue_equipment,
            **issue_fields(self, request, equipment),
        )
        self.assertEqual(models.EquipmentOperation.objects.count(), 1)

    def test_move_and_retirement_check_state_and_reason(self):
        equipment = self.register()
        fields = {"actor": self.specialist, "equipment_id": equipment.pk}
        self.assert_rule(
            "same_location", services.move_equipment,
            **fields, destination_id=self.storage.pk,
        )
        self.assert_rule(
            "retirement_reason_required", services.retire_equipment,
            **fields, reason=" ",
        )
        issue = self.submit_issue()
        services.issue_equipment(**issue_fields(self, issue, equipment))
        self.assert_rule(
            "equipment_issued", services.retire_equipment,
            **fields, reason="Износ",
        )
        available = self.register("IT-2")
        services.retire_equipment(
            actor=self.specialist, equipment_id=available.pk, reason="Износ"
        )
        self.assert_rule(
            "equipment_retired", services.move_equipment,
            actor=self.specialist, equipment_id=available.pk,
            destination_id=self.office.pk,
        )

    def test_inventory_snapshot_and_closing_are_consistent(self):
        first = self.register()
        issued = self.register("IT-2")
        request = self.submit_issue()
        services.issue_equipment(
            **(issue_fields(self, request, issued)
               | {"destination_id": self.storage.pk})
        )
        retired = self.register("IT-3")
        services.retire_equipment(
            actor=self.specialist, equipment_id=retired.pk, reason="Износ"
        )
        self.register("IT-4", location_id=self.office.pk)

        inventory = self.open_inventory()
        items = inventory.inventoryitem_set.order_by("equipment_id")
        self.assertEqual(
            list(items.values_list("equipment_id", flat=True)),
            [first.pk, issued.pk],
        )
        self.assert_rule("inventory_open", self.open_inventory)
        self.assert_rule(
            "inventory_unchecked", services.close_inventory,
            actor=self.specialist, inventory_id=inventory.pk,
        )

        models.Equipment.objects.filter(pk=first.pk).update(name="Новое имя")
        services.move_equipment(
            actor=self.specialist, equipment_id=first.pk,
            destination_id=self.office.pk,
        )
        self.register("IT-5")
        first_item, second_item = items
        self.assertEqual(first_item.equipment_name_at_open, "Ноутбук")
        self.assertEqual(first_item.inventory_number_at_open, "IT-1")
        self.assertEqual(items.count(), 2)

        results = {
            "actor": self.specialist,
            "inventory_id": inventory.pk,
            "item_id": first_item.pk,
        }
        checked = services.record_inventory_result(
            **results, result="missing", note="Перемещён после открытия"
        )
        self.assertEqual(checked.checked_by, self.specialist)
        self.assertIsNotNone(checked.checked_at)
        self.assert_rule(
            "invalid_inventory_result", services.record_inventory_result,
            **(results | {"item_id": second_item.pk}), result="pending",
        )
        services.record_inventory_result(
            **(results | {"item_id": second_item.pk}), result="found"
        )

        closed = services.close_inventory(
            actor=self.specialist, inventory_id=inventory.pk
        )
        self.assertEqual(closed.status, models.InventoryStatus.CLOSED)
        self.assertEqual(closed.closed_by, self.specialist)
        self.assert_rule(
            "inventory_closed", services.record_inventory_result,
            **results, result="found",
        )
        replacement = self.open_inventory()
        self.assertNotEqual(replacement.pk, closed.pk)

    def test_result_is_scoped_to_its_inventory(self):
        self.register()
        storage = self.open_inventory()
        office = self.open_inventory(self.office)
        item = storage.inventoryitem_set.get()
        with self.assertRaises(models.InventoryItem.DoesNotExist):
            services.record_inventory_result(
                actor=self.specialist, inventory_id=office.pk,
                item_id=item.pk, result="found",
            )
        item.refresh_from_db()
        self.assertEqual(item.result, models.InventoryResult.PENDING)

    def test_registration_and_inventory_rollback_incomplete_records(self):
        with patch.object(
            models.EquipmentOperation, "save", side_effect=RuntimeError
        ):
            with self.assertRaises(RuntimeError):
                self.register()
        self.assertFalse(models.Equipment.objects.exists())

        self.register()
        with patch.object(
            models.InventoryItem.objects, "bulk_create",
            side_effect=RuntimeError,
        ):
            with self.assertRaises(RuntimeError):
                self.open_inventory()
        self.assertFalse(models.Inventory.objects.exists())
        self.assertFalse(models.InventoryItem.objects.exists())

    def test_failed_decision_rolls_back_equipment_and_journal(self):
        equipment = self.register()
        request = self.submit_issue()
        with patch.object(
            models.EquipmentRequest, "save", side_effect=RuntimeError
        ):
            with self.assertRaises(RuntimeError):
                services.issue_equipment(
                    **issue_fields(self, request, equipment)
                )
        request.refresh_from_db()
        equipment.refresh_from_db()
        self.assertEqual(request.status, models.RequestStatus.PENDING)
        self.assertEqual(equipment.status, models.EquipmentStatus.STORED)
        self.assertEqual(equipment.location, self.storage)
        self.assertIsNone(equipment.assigned_to)
        self.assertEqual(models.EquipmentOperation.objects.count(), 1)


class ConcurrentAccountingTests(AccountingFixture, TransactionTestCase):
    def setUp(self):
        self.create_fixture()

    def run_while_locked(self, first, second):
        backend_pid = Queue()
        pause = Event()

        def run_second():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_pid.put(cursor.fetchone()[0])
                try:
                    second()
                except ValidationError as error:
                    return error.code
                return None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                first()
                future = pool.submit(run_second)
                other_pid = backend_pid.get(timeout=5)
                deadline = monotonic() + 5
                with connection.cursor() as cursor:
                    while True:
                        cursor.execute(
                            "SELECT pg_backend_pid() = ANY"
                            "(pg_blocking_pids(%s))",
                            [other_pid],
                        )
                        if cursor.fetchone()[0]:
                            break
                        if future.done():
                            outcome = future.result()
                            self.fail(f"Second action did not wait: {outcome}")
                        if monotonic() >= deadline:
                            self.fail("Second action never waited")
                        pause.wait(0.01)
            return future.result(timeout=12)

    def test_two_requests_cannot_issue_the_same_unit(self):
        equipment = self.register()
        first = self.submit_issue()
        second = self.submit_issue(self.colleague)
        result = self.run_while_locked(
            lambda: services.issue_equipment(
                **issue_fields(self, first, equipment)
            ),
            lambda: services.issue_equipment(
                **issue_fields(self, second, equipment)
            ),
        )
        self.assertEqual(result, "equipment_unavailable")
        equipment.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(equipment.assigned_to, self.employee)
        self.assertEqual(second.status, models.RequestStatus.PENDING)
        self.assertEqual(models.EquipmentOperation.objects.filter(
            kind=models.OperationKind.ISSUE
        ).count(), 1)

    def test_same_request_cannot_issue_two_units(self):
        first = self.register()
        second = self.register("IT-2")
        request = self.submit_issue()
        result = self.run_while_locked(
            lambda: services.issue_equipment(
                **issue_fields(self, request, first)
            ),
            lambda: services.issue_equipment(
                **issue_fields(self, request, second)
            ),
        )
        self.assertEqual(result, "request_closed")
        second.refresh_from_db()
        self.assertEqual(second.status, models.EquipmentStatus.STORED)
        self.assertEqual(request.operation.equipment, first)

    def test_same_location_cannot_open_two_inventories(self):
        self.register()
        self.assertEqual(
            self.run_while_locked(self.open_inventory, self.open_inventory),
            "inventory_open",
        )
        self.assertEqual(models.Inventory.objects.count(), 1)
        self.assertEqual(models.InventoryItem.objects.count(), 1)

    def test_recording_cannot_change_a_concurrently_closed_inventory(self):
        self.register()
        inventory = self.open_inventory()
        item = inventory.inventoryitem_set.get()
        args = {"actor": self.specialist, "inventory_id": inventory.pk}
        services.record_inventory_result(
            **args, item_id=item.pk, result="found"
        )
        result = self.run_while_locked(
            lambda: services.close_inventory(**args),
            lambda: services.record_inventory_result(
                **args, item_id=item.pk, result="missing",
            ),
        )
        self.assertEqual(result, "inventory_closed")
        item.refresh_from_db()
        self.assertEqual(item.result, models.InventoryResult.FOUND)
