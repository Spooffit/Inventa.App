from html import escape
from io import StringIO
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from . import models, public_pages, roles


PAGES = (
    "home", "about", "registration", "issue", "return", "move", "inventory",
    "documents", "faq", "feedback",
)


def url(name):
    return reverse(f"public:{name}")


class PublicPagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_roles", stdout=StringIO())
        cls.administrator = get_user_model().objects.create_user(
            "public-feedback-reviewer", is_staff=True
        )
        cls.administrator.groups.add(
            Group.objects.get(name=roles.ADMINISTRATOR)
        )

    def test_ten_public_pages_have_the_same_menu_and_breadcrumbs(self):
        expected = [url(name) for name in PAGES]
        self.assertEqual(len(set(expected)), 10)
        self.assertEqual(len(public_pages.MENU), 10)
        for name, address in zip(PAGES, expected, strict=True):
            with self.subTest(page=name):
                response = self.client.get(address)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.wsgi_request.user.is_authenticated)
                self.assertContains(response, "Тихонов Роман Станиславович")
                html = response.content.decode()
                self.assertRegex(html, r"<h1[^>]*>[^<]+</h1>")
                menu = html.split('aria-label="Основное меню"', 1)[1].split(
                    "</nav>", 1
                )[0]
                self.assertEqual(re.findall(r'href="([^"]+)"', menu), expected)
                self.assertEqual(menu.count('aria-current="page"'), 1)
                crumbs = html.split('aria-label="Хлебные крошки"', 1)[1].split(
                    "</nav>", 1
                )[0]
                self.assertIn('aria-current="page"', crumbs)
                if name != "home":
                    self.assertIn(f'href="{url("home")}"', crumbs)

    def test_home_does_not_expose_the_cabinet_and_articles_are_read_only(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        for route in ("dashboard", "inventory:staff-equipment"):
            response = self.client.get(reverse(route))
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.url.startswith(reverse("login")))
        self.assertEqual(self.client.post(url("issue"), {}).status_code, 405)
        self.assertContains(
            self.client.get(url("documents")), "Образец акта передачи"
        )
        self.assertContains(
            self.client.get(url("documents")), "Образец ведомости"
        )

    def test_guest_submission_appears_in_admin_and_can_be_processed(self):
        guest = Client(enforce_csrf_checks=True)
        page = guest.get(url("feedback"))
        self.assertFalse(page.wsgi_request.user.is_authenticated)
        self.assertContains(page, 'name="csrfmiddlewaretoken"')
        token = guest.cookies["csrftoken"].value
        subject = "Вопрос о выдаче <оборудования>"
        data = {
            "sender_name": "  Мария  ",
            "email": "visitor@example.test",
            "subject": subject,
            "message": "Где посмотреть ранее оформленный акт?",
            "status": models.FeedbackStatus.ARCHIVED,
            "handled_by": self.administrator.pk,
        }
        no_token = guest.post(url("feedback"), data)
        self.assertEqual(no_token.status_code, 403)
        self.assertFalse(models.FeedbackMessage.objects.exists())

        accepted = guest.post(
            url("feedback"), {**data, "csrfmiddlewaretoken": token},
            follow=True,
        )
        self.assertRedirects(accepted, url("feedback"))
        self.assertContains(accepted, "Обращение отправлено.")
        self.assertFalse(accepted.wsgi_request.user.is_authenticated)
        entry = models.FeedbackMessage.objects.get()
        self.assertEqual(entry.sender_name, "Мария")
        self.assertEqual(entry.email, data["email"])
        self.assertEqual(entry.subject, subject)
        self.assertEqual(entry.message, data["message"])
        self.assertEqual(entry.status, models.FeedbackStatus.NEW)
        self.assertIsNone(entry.handled_by)
        guest.get(url("feedback"))
        self.assertEqual(models.FeedbackMessage.objects.count(), 1)

        queue = reverse("admin:inventory_feedbackmessage_changelist")
        self.assertEqual(guest.get(queue).status_code, 302)
        self.client.force_login(self.administrator)
        self.assertContains(self.client.get(queue), escape(subject))
        detail = reverse(
            "admin:inventory_feedbackmessage_change", args=[entry.pk]
        )
        self.assertContains(self.client.get(detail), data["message"])
        marked = self.client.post(queue, {
            "action": "mark_handled", "_selected_action": [entry.pk],
            "index": "0",
        })
        self.assertEqual(marked.status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.status, models.FeedbackStatus.HANDLED)
        self.assertEqual(entry.handled_by, self.administrator)

    def test_invalid_feedback_displays_errors_without_creating_a_record(self):
        response = self.client.post(url("feedback"), {
            "sender_name": "Мария",
            "email": "invalid",
            "subject": "Слишком длинное " * 20,
            "message": "   ",
        })
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        for field in ("email", "subject", "message"):
            self.assertIn(field, form.errors)
        self.assertFalse(models.FeedbackMessage.objects.exists())
