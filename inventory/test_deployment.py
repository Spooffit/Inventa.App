import os
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.management.utils import get_random_secret_key
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from . import models, roles


class DeploymentSettingsTests(SimpleTestCase):
    def test_database_url_preserves_tls_and_decodes_components(self):
        from config.database import database_settings

        url = (
            "postgresql://demo:fake%40value@db.example.com:5433/inventa"
            "?sslmode=verify-full&channel_binding=require"
        )
        result = database_settings(url)
        self.assertEqual(result["HOST"], "db.example.com")
        self.assertEqual(result["PORT"], "5433")
        self.assertEqual(result["PASSWORD"], "fake@value")
        self.assertEqual(result["OPTIONS"]["sslmode"], "verify-full")
        self.assertEqual(result["OPTIONS"]["channel_binding"], "require")
        without_options = database_settings(url.split("?")[0])
        self.assertEqual(without_options["OPTIONS"]["sslmode"], "require")

    def test_invalid_database_url_errors_without_echoing_input(self):
        from config.database import database_settings

        with self.assertRaisesMessage(
            ImproperlyConfigured, "DATABASE_URL"
        ) as error:
            database_settings(
                "postgresql://db.example.com/test?unknown=fake-value"
            )
        self.assertNotIn("fake-value", str(error.exception))


class HealthCheckTests(TestCase):
    def test_health_returns_service_status_without_requiring_login(self):
        endpoint = reverse("health")
        response = self.client.get(endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])

        with patch(
            "config.health.connection.cursor", side_effect=OperationalError
        ):
            self.assertEqual(self.client.get(endpoint).status_code, 503)
        self.assertEqual(self.client.post(endpoint).status_code, 405)


class DemoDataTests(TestCase):
    accounts = {
        "demo_admin": (roles.ADMINISTRATOR, "INVENTA_DEMO_ADMIN_PASSWORD"),
        "demo_specialist": (
            roles.SPECIALIST, "INVENTA_DEMO_SPECIALIST_PASSWORD",
        ),
        "demo_employee": (roles.EMPLOYEE, "INVENTA_DEMO_EMPLOYEE_PASSWORD"),
    }

    def passwords(self):
        return {
            variable: get_random_secret_key()
            for _, variable in self.accounts.values()
        }

    def seed(self):
        output = StringIO()
        call_command("seed_demo", stdout=output)
        return output.getvalue()

    def test_seeds_three_roles_and_accounting_operations_once(self):
        passwords = self.passwords()
        with patch.dict(os.environ, passwords):
            output = self.seed()
        users = get_user_model().objects
        for username, (role, variable) in self.accounts.items():
            user = users.get(username=username)
            self.assertTrue(roles.has_role(user, role))
            self.assertFalse(user.is_superuser)
            self.assertTrue(user.check_password(passwords[variable]))
            self.assertNotIn(passwords[variable], output)
        self.assertTrue(
            roles.can_enter_admin(users.get(username="demo_admin"))
        )

        states = set(models.Equipment.objects.values_list("status", flat=True))
        self.assertEqual(states, set(models.EquipmentStatus.values))
        self.assertTrue(models.EquipmentRequest.objects.filter(
            status=models.RequestStatus.PENDING,
        ).exists())
        self.assertEqual(set(
            models.EquipmentOperation.objects.values_list("kind", flat=True)
        ), set(models.OperationKind.values))
        self.assertTrue(models.Inventory.objects.filter(
            status=models.InventoryStatus.CLOSED,
        ).exists())
        self.assertTrue(models.EquipmentAttachment.objects.exists())
        self.assertTrue(models.FeedbackMessage.objects.exists())

        hashes = dict(users.values_list("username", "password"))
        operation_count = models.EquipmentOperation.objects.count()
        models.Equipment.objects.filter(inventory_number="DEMO-001").update(
            name="Название после правки"
        )
        with patch.dict(os.environ, self.passwords()):
            self.seed()
        self.assertEqual(
            dict(users.values_list("username", "password")), hashes
        )
        self.assertEqual(
            models.EquipmentOperation.objects.count(), operation_count
        )
        self.assertEqual(
            models.Equipment.objects.get(inventory_number="DEMO-001").name,
            "Название после правки",
        )

    def test_missing_password_does_not_leave_partial_data(self):
        missing_password = "INVENTA_DEMO_EMPLOYEE_PASSWORD"
        with patch.dict(os.environ, {missing_password: ""}):
            with self.assertRaisesMessage(CommandError, missing_password):
                self.seed()
        self.assertFalse(models.Department.objects.exists())
        self.assertFalse(get_user_model().objects.exists())

    def test_user_collision_preserves_existing_account_and_rolls_back(self):
        users = get_user_model().objects
        original = users.create_user("demo_employee")
        with patch.dict(os.environ, self.passwords()):
            with self.assertRaisesMessage(CommandError, "demo_employee"):
                self.seed()
        self.assertFalse(models.Department.objects.exists())
        self.assertEqual(
            list(users.values_list("pk", flat=True)), [original.pk]
        )
        self.assertFalse(original.groups.exists())
