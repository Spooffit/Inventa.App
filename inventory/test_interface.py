from io import StringIO

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from . import models, roles


class InterfaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_roles", stdout=StringIO())
        cls.employee = get_user_model().objects.create_user("test-employee")
        cls.employee.groups.add(Group.objects.get(name=roles.EMPLOYEE))
        cls.specialist = get_user_model().objects.create_user(
            "test-specialist"
        )
        cls.specialist.groups.add(Group.objects.get(name=roles.SPECIALIST))
        cls.administrator = get_user_model().objects.create_superuser(
            "test-administrator"
        )

    def assert_breadcrumbs(self, response, current):
        html = response.content.decode()
        self.assertTrue(
            'aria-label="Хлебные крошки"' in html,
            "Страница без хлебных крошек",
        )
        breadcrumbs = html.split('aria-label="Хлебные крошки"', 1)[1]
        breadcrumbs = breadcrumbs.split("</nav>", 1)[0]
        self.assertInHTML(
            f'<a href="{reverse("public:home")}">Главная</a>', breadcrumbs
        )
        self.assertInHTML(
            f'<span aria-current="page">{current}</span>', breadcrumbs
        )

    def assert_notice(self, response, role, message):
        self.assertInHTML(
            f'<span role="{role}">{message}</span>', response.content.decode()
        )
        self.assertContains(response, 'aria-label="Закрыть уведомление"')

    def test_login_breadcrumbs_link_to_public_home(self):
        self.assert_breadcrumbs(self.client.get(reverse("login")), "Вход")

    def test_access_denied_breadcrumbs_link_to_public_home(self):
        self.client.force_login(self.employee)
        response = self.client.get(reverse("inventory:staff-equipment"))
        self.assertEqual(response.status_code, 403)
        self.assert_breadcrumbs(response, "Доступ запрещён")

    def test_admin_login_breadcrumbs_link_to_public_home(self):
        response = self.client.get(reverse("admin:login"))
        self.assert_breadcrumbs(response, "Вход в админку")

    def test_admin_dashboard_breadcrumbs_link_to_public_home(self):
        self.client.force_login(self.administrator)
        response = self.client.get(reverse("admin:index"))
        self.assert_breadcrumbs(response, "Управление системой")

    def test_admin_catalog_and_feedback_use_russian_labels(self):
        category = models.EquipmentCategory.objects.create(name="Ноутбуки")
        models.EquipmentCategory.objects.create(name="Мониторы")
        models.Department.objects.create(code="IT", name="ИТ")
        models.Department.objects.create(code="HR", name="Кадры")
        models.FeedbackMessage.objects.create(
            subject="Справка", sender_name="Мария",
            email="visitor@example.test", message="Вопрос об учёте",
        )
        LogEntry.objects.create(
            user=self.administrator,
            content_type=ContentType.objects.get_for_model(category),
            object_id=str(category.pk),
            object_repr=str(category),
            action_flag=ADDITION,
        )
        self.client.force_login(self.administrator)
        for model, labels in (
            ("department", ("Подразделения", "Действует")),
            ("location", ("Места размещения", "Подразделение")),
            ("equipmentcategory", ("Категории оборудования", "Действует")),
            ("equipmentmodel", ("Модели оборудования", "Категория")),
            ("feedbackmessage", ("Обращения", "Отправлено", "Обработал")),
        ):
            with self.subTest(model=model):
                url = reverse(f"admin:inventory_{model}_changelist")
                response = self.client.get(url)
                self.assertInHTML(
                    '<a href="/admin/inventory/">Учёт</a>',
                    response.content.decode(),
                )
                for label in labels:
                    self.assertContains(response, label)
        categories = self.client.get(
            reverse("admin:inventory_equipmentcategory_changelist")
        )
        self.assertContains(categories, "<h1>Категории оборудования</h1>")
        self.assertContains(categories, "Добавить запись")
        self.assertContains(categories, 'alt="Да"')
        self.assertNotContains(categories, 'alt="True"')
        category_add = self.client.get(
            reverse("admin:inventory_equipmentcategory_add")
        )
        self.assertContains(category_add, "Создано")
        self.assertNotContains(category_add, "Добавить категория оборудования")
        dashboard = self.client.get(reverse("admin:index"))
        self.assertContains(dashboard, ">Категория оборудования</span>")

    def test_admin_role_permissions_have_russian_labels(self):
        group = Group.objects.get(name=roles.ADMINISTRATOR)
        url = reverse("admin:auth_group_change", args=[group.pk])
        self.client.force_login(self.administrator)
        response = self.client.get(url)
        self.assertContains(response, "Добавление: Учёт | категория оборудования")
        self.assertNotContains(response, "Can add equipment category")
        user_page = self.client.get(
            reverse("admin:auth_user_change", args=[self.specialist.pk])
        )
        self.assertContains(
            user_page, "Добавление: Учёт | категория оборудования"
        )
        group.user_set.add(self.specialist)
        self.specialist.is_staff = True
        self.specialist.save(update_fields=["is_staff"])
        self.client.force_login(self.specialist)
        self.assertContains(
            self.client.get(url), "Добавление: Учёт | категория оборудования"
        )

    def test_public_feedback_success_notice_is_shown_once(self):
        address = reverse("public:feedback")
        response = self.client.post(address, {
            "sender_name": "Мария",
            "email": "visitor@example.test",
            "subject": "Справка",
            "message": "Где посмотреть оформленный акт?",
        }, follow=True)
        self.assertRedirects(response, address)
        self.assert_notice(response, "status", "Обращение отправлено.")
        self.assertNotContains(
            self.client.get(address), "Обращение отправлено."
        )

    def test_invalid_public_feedback_shows_notice_and_inline_errors(self):
        response = self.client.post(reverse("public:feedback"), {
            "sender_name": "Мария",
            "email": "invalid",
            "subject": "Справка",
            "message": "Где посмотреть оформленный акт?",
        })
        self.assertContains(response, 'id="id_email_error"')
        self.assert_notice(
            response, "alert",
            "Не удалось выполнить действие. Проверьте сообщения в форме.",
        )

    def test_specialist_error_notice_survives_redirect_once(self):
        self.client.force_login(self.specialist)
        department = models.Department.objects.create(code="IT", name="ИТ")
        location = models.Location.objects.create(
            department=department, code="STORE", name="Склад"
        )
        category = models.EquipmentCategory.objects.create(name="Ноутбуки")
        model = models.EquipmentModel.objects.create(
            category=category, manufacturer="Inventa", name="Notebook"
        )
        equipment = models.Equipment.objects.create(
            inventory_number="TEST-001", name="Ноутбук",
            model=model, location=location,
        )
        inventory = models.Inventory.objects.create(
            title="Проверка", location=location, opened_by=self.specialist
        )
        models.InventoryItem.objects.create(
            inventory=inventory, equipment=equipment,
            inventory_number_at_open="TEST-001",
            equipment_name_at_open="Ноутбук",
        )

        response = self.client.post(
            reverse("inventory:staff-close-inventory", args=[inventory.pk]),
            follow=True,
        )
        address = reverse("inventory:staff-inventory", args=[inventory.pk])
        message = "Отметьте результат проверки по каждой строке."
        self.assertRedirects(response, address)
        self.assert_notice(response, "alert", message)
        self.assertNotContains(self.client.get(address), message)
