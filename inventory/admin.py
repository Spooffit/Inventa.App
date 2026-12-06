from django import forms
from django.contrib import admin, messages
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.utils import timezone

from . import models, roles


class InventaAdminAuthenticationForm(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not roles.can_enter_admin(user):
            raise ValidationError(
                "У этой учётной записи нет доступа к админке.",
                code="admin_access_denied",
            )


class InventaAdminSite(admin.AdminSite):
    login_form = InventaAdminAuthenticationForm
    login_template = "inventory/admin/login.html"
    index_template = "inventory/admin/index.html"
    site_header = "Администрирование Inventa"
    site_title = "Inventa"
    index_title = "Управление системой"

    def has_permission(self, request):
        return roles.can_enter_admin(request.user)

    def get_app_list(self, request, app_label=None):
        apps = super().get_app_list(request, app_label)
        labels = {
            "User": "Пользователи",
            "Group": "Роли и права",
            "Department": "Подразделения",
            "Location": "Места размещения",
            "EquipmentCategory": "Категории оборудования",
            "EquipmentModel": "Модели оборудования",
            "FeedbackMessage": "Обратная связь",
        }
        for app in apps:
            app["name"] = {"auth": "Доступ", "inventory": "Учёт"}.get(
                app["app_label"], app["name"]
            )
            for model in app["models"]:
                model["name"] = labels.get(model["object_name"], model["name"])
        return apps


site = InventaAdminSite()


@admin.register(get_user_model(), site=site)
class ManagedUserAdmin(UserAdmin):
    list_display = ("username", "email", "first_name", "last_name", "is_staff")
    list_editable = ()

    def get_queryset(self, request):
        users = super().get_queryset(request)
        if request.user.is_superuser:
            return users
        return users.filter(is_superuser=False, is_staff=False).exclude(
            groups__name=roles.ADMINISTRATOR
        )

    def get_fieldsets(self, request, obj=None):
        if request.user.is_superuser or obj is None:
            return super().get_fieldsets(request, obj)
        return (
            (None, {"fields": ("username", "password")}),
            ("Профиль", {"fields": ("first_name", "last_name", "email")}),
            ("Доступ", {"fields": ("is_active", "groups")}),
        )

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "groups" and not request.user.is_superuser:
            kwargs["queryset"] = Group.objects.filter(
                name__in=(roles.SPECIALIST, roles.EMPLOYEE)
            )
        return super().formfield_for_manytomany(db_field, request, **kwargs)


site.register(Group, GroupAdmin)


class CatalogForm(forms.ModelForm):
    class Meta:
        labels = {
            "code": "Код",
            "name": "Название",
            "description": "Описание",
            "is_active": "Действует",
            "department": "Подразделение",
            "category": "Категория",
            "manufacturer": "Производитель",
        }


class CatalogAdmin(admin.ModelAdmin):
    form = CatalogForm
    readonly_fields = ("created_at",)
    list_display = ("display_name", "active")
    list_filter = ("is_active",)
    search_fields = ("name",)

    @admin.display(description="Название", ordering="name")
    def display_name(self, entry):
        return entry.name

    @admin.display(description="Действует", ordering="is_active", boolean=True)
    def active(self, entry):
        return entry.is_active


@admin.register(models.Department, site=site)
class DepartmentAdmin(CatalogAdmin):
    search_fields = ("name", "code")


@admin.register(models.Location, site=site)
class LocationAdmin(CatalogAdmin):
    list_select_related = ("department",)
    list_filter = ("department", "is_active")
    search_fields = ("name", "code", "department__name")


site.register(models.EquipmentCategory, CatalogAdmin)


@admin.register(models.EquipmentModel, site=site)
class EquipmentModelAdmin(CatalogAdmin):
    list_select_related = ("category",)
    search_fields = ("name", "manufacturer")
    list_filter = ("category", "is_active")


@admin.register(models.FeedbackMessage, site=site)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ("topic", "state", "submitted_at", "handled_by")
    list_filter = ("status", "submitted_at")
    list_select_related = ("handled_by",)
    search_fields = ("subject", "sender_name", "email", "message")
    actions = ("mark_handled", "archive_handled")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        # Only the list actions can change feedback.
        return obj is None and super().has_change_permission(request)

    @admin.display(description="Тема", ordering="subject")
    def topic(self, entry):
        return entry.subject

    @admin.display(description="Статус", ordering="status")
    def state(self, entry):
        return entry.get_status_display()

    @admin.action(permissions=["change"], description="Отметить обработанными")
    def mark_handled(self, request, queryset):
        count = queryset.filter(status=models.FeedbackStatus.NEW).update(
            status=models.FeedbackStatus.HANDLED,
            handled_by=request.user,
            handled_at=timezone.now(),
        )
        self.message_user(
            request, f"Отмечено обработанными: {count}",
            messages.SUCCESS if count else messages.WARNING,
        )

    @admin.action(
        permissions=["change"], description="Архивировать обработанные"
    )
    def archive_handled(self, request, queryset):
        count = queryset.filter(status=models.FeedbackStatus.HANDLED).update(
            status=models.FeedbackStatus.ARCHIVED,
        )
        self.message_user(
            request, f"Перенесено в архив: {count}",
            messages.SUCCESS if count else messages.WARNING,
        )
