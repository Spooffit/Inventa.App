from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string

from . import models, roles


TEST_PASSWORD = get_random_string(24)


def workspace(name, *args):
    return reverse(f"inventory:{name}", args=args)


class WorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_roles", stdout=StringIO())
        cls.admin = cls.make_user("manager", roles.ADMINISTRATOR, staff=True)
        cls.specialist = cls.make_user("operator", roles.SPECIALIST)
        cls.employee = cls.make_user("employee", roles.EMPLOYEE)
        cls.colleague = cls.make_user("colleague", roles.EMPLOYEE)
        cls.owner = get_user_model().objects.create_superuser(
            "owner", password=TEST_PASSWORD
        )
        department = models.Department.objects.create(code="IT", name="ИТ")
        cls.storage = models.Location.objects.create(
            department=department, code="STORE", name="Склад"
        )
        cls.office = models.Location.objects.create(
            department=department, code="OFF", name="Кабинет"
        )
        category = models.EquipmentCategory.objects.create(name="Ноутбуки")
        cls.model = models.EquipmentModel.objects.create(
            category=category, manufacturer="Inventa", name="Notebook"
        )

    @staticmethod
    def make_user(username, group, *, staff=False):
        user = get_user_model().objects.create_user(
            username, password=TEST_PASSWORD, is_staff=staff
        )
        user.groups.add(Group.objects.get(name=group))
        return user

    def sign_in_as(self, actor):
        self.client.force_login(actor)

    def test_role_setup_is_repeatable_and_keeps_memberships(self):
        before = {
            group.name: set(group.permissions.values_list("pk", flat=True))
            for group in Group.objects.prefetch_related("permissions")
        }
        call_command("setup_roles", stdout=StringIO())
        after = {
            group.name: set(group.permissions.values_list("pk", flat=True))
            for group in Group.objects.prefetch_related("permissions")
        }
        self.assertEqual(after, before)
        self.assertEqual(set(after), {
            roles.ADMINISTRATOR, roles.SPECIALIST, roles.EMPLOYEE,
        })
        self.assertTrue(
            self.employee.groups.filter(name=roles.EMPLOYEE).exists()
        )
        self.assertTrue(
            self.admin.has_perm("inventory.change_feedbackmessage")
        )
        self.assertFalse(self.admin.has_perm("auth.change_group"))
        self.assertTrue(self.specialist.has_perm("inventory.change_equipment"))
        self.assertFalse(self.specialist.has_perm("auth.change_user"))
        self.assertTrue(
            self.employee.has_perm("inventory.add_equipmentrequest")
        )
        self.assertFalse(self.employee.has_perm("inventory.change_equipment"))

    def test_login_routes_to_each_workspace(self):
        self.assertRedirects(
            self.client.get(workspace("staff-equipment")),
            f'{reverse("login")}?next={workspace("staff-equipment")}',
        )
        for actor, landing in (
            (self.employee, workspace("employee-equipment")),
            (self.specialist, workspace("staff-equipment")),
            (self.admin, reverse("admin:index")),
        ):
            with self.subTest(actor=actor):
                self.client.logout()
                response = self.client.post(
                    reverse("login"),
                    {"username": actor.username,
                     "password": TEST_PASSWORD},
                    follow=True,
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.redirect_chain[-1], (landing, 302))

    def test_cabinets_are_strictly_scoped_and_posts_require_csrf(self):
        staff_pages = (
            "staff-equipment", "staff-register", "staff-journal",
            "staff-requests", "staff-inventories",
        )
        employee_pages = (
            "employee-equipment", "employee-new-request", "employee-requests",
            "employee-history", "employee-acts",
        )
        self.sign_in_as(self.employee)
        for page in staff_pages:
            self.assertEqual(self.client.get(workspace(page)).status_code, 403)
        for page in employee_pages:
            self.assertEqual(self.client.get(workspace(page)).status_code, 200)
        self.assertEqual(
            self.client.post(workspace("staff-register"), {}).status_code, 403
        )
        self.sign_in_as(self.specialist)
        for page in employee_pages:
            self.assertEqual(self.client.get(workspace(page)).status_code, 403)
        for page in staff_pages:
            self.assertEqual(self.client.get(workspace(page)).status_code, 200)

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.specialist)
        self.assertEqual(
            client.post(workspace("staff-register"), {}).status_code, 403
        )
        form = client.get(workspace("staff-register"))
        csrf = client.cookies["csrftoken"].value
        self.assertContains(form, "csrfmiddlewaretoken")
        self.assertEqual(
            client.post(
                workspace("staff-register"),
                {**self.registration_data(), "csrfmiddlewaretoken": csrf},
            ).status_code,
            302,
        )

    def test_admin_isolation_and_mass_feedback_transitions(self):
        self.specialist.is_staff = True
        self.specialist.save(update_fields=["is_staff"])
        self.sign_in_as(self.specialist)
        self.assertEqual(
            self.client.get(reverse("admin:index")).status_code, 302
        )
        self.client.logout()
        denied = self.client.post(reverse("admin:login"), {
            "username": self.specialist.username, "password": TEST_PASSWORD,
        })
        self.assertContains(denied, "нет доступа к админке")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.sign_in_as(self.admin)
        self.assertEqual(
            self.client.get(workspace("staff-equipment")).status_code, 403
        )
        for page in (
            "auth_user", "auth_group", "inventory_department",
            "inventory_location", "inventory_feedbackmessage",
        ):
            self.assertEqual(
                self.client.get(
                    reverse(f"admin:{page}_changelist")
                ).status_code,
                200,
            )
        owner_change = reverse("admin:auth_user_change", args=[self.owner.pk])
        self.assertRedirects(
            self.client.get(owner_change), reverse("admin:index"),
            fetch_redirect_response=False,
        )

        new = self.feedback("Новое")
        closed = self.feedback("Старое", status=models.FeedbackStatus.ARCHIVED)
        list_url = reverse("admin:inventory_feedbackmessage_changelist")
        response = self.client.post(list_url, {
            "action": "mark_handled",
            "_selected_action": [new.pk, closed.pk],
            "index": "0",
        })
        self.assertEqual(response.status_code, 302)
        new.refresh_from_db()
        closed.refresh_from_db()
        self.assertEqual(new.status, models.FeedbackStatus.HANDLED)
        self.assertEqual(new.handled_by, self.admin)
        self.assertEqual(closed.handled_by, self.owner)
        handled_at = new.handled_at
        other = self.feedback("Открытое")
        response = self.client.post(list_url, {
            "action": "archive_handled",
            "_selected_action": [new.pk, other.pk],
            "index": "0",
        })
        self.assertEqual(response.status_code, 302)
        new.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(new.status, models.FeedbackStatus.ARCHIVED)
        self.assertEqual(new.handled_at, handled_at)
        self.assertEqual(other.status, models.FeedbackStatus.NEW)
        detail = reverse(
            "admin:inventory_feedbackmessage_change", args=[other.pk]
        )
        self.assertEqual(
            self.client.post(detail, {"status": "archived"}).status_code, 403
        )

    def test_delegated_admin_can_assign_only_operational_roles(self):
        self.sign_in_as(self.admin)
        change = reverse("admin:auth_user_change", args=[self.colleague.pk])
        admin_group = Group.objects.get(name=roles.ADMINISTRATOR)
        specialist_group = Group.objects.get(name=roles.SPECIALIST)
        extra_permission = Permission.objects.get(
            content_type__app_label="auth", codename="change_group"
        )
        user_data = {
            "username": self.colleague.username,
            "is_active": "on",
            "is_staff": "on",
            "is_superuser": "on",
            "user_permissions": [extra_permission.pk],
        }
        forbidden = self.client.post(
            change, {**user_data, "groups": [admin_group.pk]}
        )
        self.assertEqual(forbidden.status_code, 200)
        self.assertTrue(forbidden.context["adminform"].form.errors["groups"])
        allowed = self.client.post(
            change, {**user_data, "groups": [specialist_group.pk]}
        )
        self.assertEqual(allowed.status_code, 302)
        self.colleague.refresh_from_db()
        self.assertEqual(list(self.colleague.groups.all()), [specialist_group])
        self.assertFalse(self.colleague.is_staff)
        self.assertFalse(self.colleague.is_superuser)
        self.assertFalse(self.colleague.user_permissions.exists())

        add_department = reverse("admin:inventory_department_add")
        department = self.client.post(add_department, {
            "code": " lab ", "name": "Лаборатория", "is_active": "on",
        })
        self.assertEqual(department.status_code, 302)
        self.assertTrue(models.Department.objects.filter(code="LAB").exists())

    def feedback(self, subject, *, status=models.FeedbackStatus.NEW):
        fields = {}
        if status != models.FeedbackStatus.NEW:
            fields = {"handled_by": self.owner, "handled_at": timezone.now()}
        return models.FeedbackMessage.objects.create(
            subject=subject, sender_name="Посетитель",
            email="visitor@example.test", message="Обращение",
            status=status, **fields,
        )

    def registration_data(self):
        return {
            "inventory_number": "INV-101", "name": "Ноутбук для учёта",
            "model_id": self.model.pk, "location_id": self.storage.pk,
            "condition": models.EquipmentCondition.WORKING,
        }

    def assert_post_redirect(self, name, data, *args):
        response = self.client.post(workspace(name, *args), data)
        self.assertEqual(response.status_code, 302, response.content[:2000])

    def test_full_accounting_flow_and_object_access(self):
        self.sign_in_as(self.specialist)
        self.assert_post_redirect("staff-register", self.registration_data())
        equipment = models.Equipment.objects.get(inventory_number="INV-101")
        duplicate = self.client.post(
            workspace("staff-register"), self.registration_data()
        )
        self.assertContains(duplicate, "Инвентарный номер уже используется")
        self.sign_in_as(self.employee)
        self.assert_post_redirect(
            "employee-issue-request",
            {"subject": "Нужен ноутбук", "model_id": self.model.pk},
        )
        issued = models.EquipmentRequest.objects.get(
            requested_by=self.employee
        )
        self.sign_in_as(self.specialist)
        self.assert_post_redirect(
            "staff-fulfill",
            {"equipment_id": equipment.pk, "destination_id": self.office.pk},
            issued.pk,
        )
        equipment.refresh_from_db()
        self.assertEqual(equipment.assigned_to, self.employee)
        self.sign_in_as(self.colleague)
        self.assertNotContains(
            self.client.get(workspace("employee-equipment")), "INV-101"
        )
        self.assertNotContains(
            self.client.get(workspace("employee-requests")), "Нужен ноутбук"
        )
        self.assertEqual(
            self.client.get(
                workspace("employee-act", issued.operation.pk)
            ).status_code,
            404,
        )
        forged_return = self.client.post(
            workspace("employee-return-request"),
            {"subject": "Возврат чужого", "equipment_id": equipment.pk},
        )
        self.assertEqual(forged_return.status_code, 200)
        self.assertFalse(models.EquipmentRequest.objects.filter(
            requested_by=self.colleague
        ).exists())

        self.sign_in_as(self.employee)
        self.assertContains(
            self.client.get(workspace("employee-equipment")), "INV-101"
        )
        self.assertContains(
            self.client.get(workspace("employee-act", issued.operation.pk)),
            "INV-101",
        )
        self.assert_post_redirect(
            "employee-return-request",
            {"subject": "Возврат", "equipment_id": equipment.pk},
        )
        returned = models.EquipmentRequest.objects.get(
            kind=models.RequestKind.RETURN
        )
        self.sign_in_as(self.specialist)
        self.assert_post_redirect(
            "staff-fulfill", {"destination_id": self.storage.pk}, returned.pk
        )
        self.assert_post_redirect(
            "staff-move", {"destination_id": self.office.pk}, equipment.pk
        )

        self.assert_post_redirect(
            "staff-open-inventory",
            {"title": "Сверка кабинета", "location_id": self.office.pk},
        )
        inventory = models.Inventory.objects.get()
        item = inventory.inventoryitem_set.get()
        invalid_close = self.client.post(
            workspace("staff-close-inventory", inventory.pk)
        )
        self.assertEqual(invalid_close.status_code, 302)
        inventory.refresh_from_db()
        self.assertEqual(inventory.status, models.InventoryStatus.OPEN)
        self.assert_post_redirect(
            "staff-record-item", {"result": "found"}, inventory.pk, item.pk
        )
        self.assert_post_redirect("staff-close-inventory", {}, inventory.pk)
        inventory.refresh_from_db()
        self.assertEqual(inventory.status, models.InventoryStatus.CLOSED)
        self.assert_post_redirect(
            "staff-retire", {"reason": "Износ"}, equipment.pk
        )
        equipment.refresh_from_db()
        self.assertEqual(equipment.status, models.EquipmentStatus.RETIRED)
        self.assertEqual(
            list(models.EquipmentOperation.objects.order_by("pk")
                 .values_list("kind", flat=True)),
            ["register", "issue", "return", "move", "retire"],
        )
        self.assertContains(
            self.client.get(workspace("staff-journal"), {"q": "inv-101"}),
            "Списание",
        )
        self.sign_in_as(self.employee)
        self.assertNotContains(
            self.client.get(workspace("employee-history")), "Списание"
        )
        self.assertContains(
            self.client.get(workspace("employee-acts")), "INV-101"
        )
