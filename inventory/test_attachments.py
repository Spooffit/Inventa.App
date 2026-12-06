from io import BytesIO, StringIO
from urllib.parse import unquote

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pypdf import PdfWriter

from . import models, roles, services


def url(name, *args):
    return reverse(f"inventory:{name}", args=args)


def image_bytes(format_name, *, pnginfo=None, dimensions=(4, 3)):
    stream = BytesIO()
    Image.new("RGB", dimensions).save(stream, format_name, pnginfo=pnginfo)
    return stream.getvalue()


def pdf_bytes(*, encrypted=False):
    stream = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    if encrypted:
        writer.encrypt("sample")
    writer.write(stream)
    return stream.getvalue()


class EquipmentAttachmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_roles", stdout=StringIO())
        cls.specialist = cls.user("specialist", roles.SPECIALIST)
        cls.employee = cls.user("employee", roles.EMPLOYEE)
        cls.colleague = cls.user("colleague", roles.EMPLOYEE)
        cls.admin = cls.user("admin", roles.ADMINISTRATOR, staff=True)
        department = models.Department.objects.create(code="IT", name="ИТ")
        cls.location = models.Location.objects.create(
            department=department, code="STORE", name="Склад"
        )
        category = models.EquipmentCategory.objects.create(name="Ноутбуки")
        model = models.EquipmentModel.objects.create(
            category=category, manufacturer="Inventa", name="Notebook"
        )
        cls.issued, cls.stored = [
            services.register_equipment(
                actor=cls.specialist, inventory_number=number,
                name=name, model_id=model.pk, location_id=cls.location.pk,
            )
            for number, name in (("INV-01", "Ноутбук"), ("INV-02", "Запасной"))
        ]
        request = services.submit_issue_request(
            actor=cls.employee, model_id=model.pk, subject="Выдача"
        )
        services.issue_equipment(
            actor=cls.specialist, request_id=request.pk,
            equipment_id=cls.issued.pk, destination_id=cls.location.pk,
        )

    @staticmethod
    def user(username, role, *, staff=False):
        user = get_user_model().objects.create_user(username, is_staff=staff)
        user.groups.add(Group.objects.get(name=role))
        return user

    def post_file(self, name, content, *, client=None):
        endpoint = url("staff-equipment-detail", self.issued.pk)
        return (client or self.client).post(endpoint, {
            "file": SimpleUploadedFile(
                name, content, content_type="application/octet-stream"
            ),
        })

    def upload(self, name, content):
        response = self.post_file(name, content)
        self.assertRedirects(
            response, url("staff-equipment-detail", self.issued.pk),
            fetch_redirect_response=False,
        )
        return models.EquipmentAttachment.objects.get(original_name=name)

    def verify_download(self, endpoint, name, content_type, content):
        response = self.client.get(endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], content_type)
        self.assertEqual(int(response["Content-Length"]), len(content))
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])
        disposition = unquote(response["Content-Disposition"])
        self.assertTrue(disposition.startswith("attachment;"))
        self.assertIn(name, disposition)
        self.assertEqual(b"".join(response.streaming_content), content)

    def test_staff_upload_detects_contents_and_employee_downloads(self):
        for name, kind, content in (
            ("Паспорт.PDF", models.AttachmentType.PDF, pdf_bytes()),
            ("Фото.png", models.AttachmentType.PNG, image_bytes("PNG")),
            ("Фото.jpeg", models.AttachmentType.JPEG, image_bytes("JPEG")),
        ):
            with self.subTest(name=name):
                self.client.force_login(self.specialist)
                entry = self.upload(name, content)
                self.assertEqual(entry.equipment_id, self.issued.pk)
                self.assertEqual(entry.uploaded_by_id, self.specialist.pk)
                self.assertEqual(entry.content_type, kind)
                self.assertEqual(bytes(entry.content), content)
                card = url("staff-equipment-detail", self.issued.pk)
                staff_download = url(
                    "staff-equipment-attachment", self.issued.pk, entry.pk
                )
                self.assertContains(
                    self.client.get(url("staff-equipment")), card
                )
                self.assertContains(self.client.get(card), staff_download)
                self.verify_download(staff_download, name, kind, content)

                self.client.force_login(self.employee)
                card = url("employee-equipment-detail", self.issued.pk)
                employee_download = url(
                    "employee-equipment-attachment", self.issued.pk, entry.pk
                )
                self.assertContains(
                    self.client.get(url("employee-equipment")), card
                )
                page = self.client.get(card)
                self.assertContains(page, employee_download)
                self.assertNotContains(page, "multipart/form-data")
                self.verify_download(employee_download, name, kind, content)

    def test_rejects_empty_oversized_unsupported_and_invalid_files(self):
        self.client.force_login(self.specialist)
        for name, content in (
            ("empty.png", b""),
            ("large.png", b"x" * (models.ATTACHMENT_MAX_BYTES + 1)),
            ("unknown.txt", pdf_bytes()),
            ("mismatch.png", pdf_bytes()),
            ("broken.pdf", b"%PDF-1.7\ntruncated"),
            ("broken.jpg", image_bytes("JPEG")[:-20]),
            ("broken.png", image_bytes("PNG")[:-20]),
            ("protected.pdf", pdf_bytes(encrypted=True)),
            (
                "too-many-pixels.png",
                image_bytes("PNG", dimensions=(5000, 4801)),
            ),
        ):
            with self.subTest(name=name):
                response = self.post_file(name, content)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].has_error("file"))
                self.assertFalse(models.EquipmentAttachment.objects.exists())

    def test_accepts_exactly_two_mebibytes(self):
        self.client.force_login(self.specialist)
        info = PngInfo()
        info.add_text("Comment", "x")
        extra = models.ATTACHMENT_MAX_BYTES - len(
            image_bytes("PNG", pnginfo=info)
        )
        info = PngInfo()
        info.add_text("Comment", "x" * (extra + 1))
        content = image_bytes("PNG", pnginfo=info)
        self.assertEqual(len(content), models.ATTACHMENT_MAX_BYTES)
        entry = self.upload("limit.png", content)
        self.assertEqual(len(entry.content), models.ATTACHMENT_MAX_BYTES)

    def test_role_ownership_equipment_pair_and_return_are_enforced(self):
        staff_card = url("staff-equipment-detail", self.issued.pk)
        employee_card = url("employee-equipment-detail", self.issued.pk)
        self.client.force_login(self.specialist)
        entry = self.upload("photo.png", image_bytes("PNG"))
        staff = url("staff-equipment-attachment", self.issued.pk, entry.pk)
        employee = url(
            "employee-equipment-attachment", self.issued.pk, entry.pk
        )
        self.assertEqual(self.client.get(url(
            "staff-equipment-attachment", self.stored.pk, entry.pk
        )).status_code, 404)
        self.assertEqual(self.client.post(staff).status_code, 405)
        self.assertEqual(self.client.get(employee).status_code, 403)

        self.client.logout()
        for endpoint in (staff_card, staff, employee_card, employee):
            self.assertEqual(self.client.get(endpoint).status_code, 302)
        self.assertEqual(self.post_file("denied.png", b"x").status_code, 302)

        self.client.force_login(self.admin)
        for endpoint in (staff_card, staff, employee_card, employee):
            self.assertEqual(self.client.get(endpoint).status_code, 403)
        self.assertEqual(self.post_file("denied.png", b"x").status_code, 403)

        self.client.force_login(self.colleague)
        self.assertEqual(self.client.get(employee_card).status_code, 404)
        self.assertEqual(self.client.get(employee).status_code, 404)

        self.client.force_login(self.employee)
        self.assertEqual(self.client.get(staff).status_code, 403)
        self.assertEqual(self.client.post(employee_card).status_code, 405)
        self.assertEqual(self.post_file("denied.png", b"x").status_code, 403)
        self.assertEqual(self.client.get(employee_card).status_code, 200)
        self.assertEqual(self.client.get(url(
            "employee-equipment-detail", self.stored.pk
        )).status_code, 404)

        request = services.submit_return_request(
            actor=self.employee, equipment_id=self.issued.pk, subject="Возврат"
        )
        services.return_equipment(
            actor=self.specialist, request_id=request.pk,
            destination_id=self.location.pk,
        )
        self.assertEqual(self.client.get(employee_card).status_code, 404)
        self.assertEqual(self.client.get(employee).status_code, 404)
        self.assertEqual(models.EquipmentAttachment.objects.count(), 1)

    def test_upload_requires_csrf_and_change_permission(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.specialist)
        page = client.get(url("staff-equipment-detail", self.issued.pk))
        self.assertContains(page, "multipart/form-data")
        self.assertEqual(
            self.post_file("photo.png", image_bytes("PNG"), client=client)
            .status_code,
            403,
        )
        endpoint = url("staff-equipment-detail", self.issued.pk)
        response = client.post(endpoint, {
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
            "file": SimpleUploadedFile("photo.png", image_bytes("PNG")),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(models.EquipmentAttachment.objects.count(), 1)

        group = Group.objects.get(name=roles.SPECIALIST)
        group.permissions.remove(
            group.permissions.get(codename="change_equipment")
        )
        self.client.force_login(self.specialist)
        self.assertNotContains(
            self.client.get(endpoint), "multipart/form-data"
        )
        self.assertEqual(
            self.post_file("denied.png", image_bytes("PNG")).status_code, 403
        )
        self.assertEqual(models.EquipmentAttachment.objects.count(), 1)
