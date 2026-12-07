from django import forms
from django.contrib import admin, messages
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.templatetags.static import static
from django.utils import timezone
from django.utils.html import format_html
from django.utils.text import capfirst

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
            "FeedbackMessage": "Обратная связь",
        }
        for app in apps:
            if app["app_label"] == "auth":
                app["name"] = "Доступ"
            for model in app["models"]:
                model["name"] = labels.get(model["object_name"], model["name"])
        return apps


site = InventaAdminSite()


def permission_label(permission):
    action, _, model = permission.codename.partition("_")
    actions = {
        "add": "Добавление",
        "change": "Изменение",
        "delete": "Удаление",
        "view": "Просмотр",
    }
    if model != permission.content_type.model or action not in actions:
        return str(permission)
    return f"{actions[action]}: {permission.content_type.app_labeled_name}"


def localize_permission_choices(field):
    if field is not None:
        field.queryset = field.queryset.select_related("content_type")
        field.label_from_instance = permission_label
    return field


def boolean_icon(value):
    filename, label = ("icon-yes.svg", "Да") if value else ("icon-no.svg", "Нет")
    return format_html(
        '<img src="{}" alt="{}">', static(f"admin/img/{filename}"), label
    )


@admin.register(get_user_model(), site=site)
class ManagedUserAdmin(UserAdmin):
    list_display = ("username", "email", "first_name", "last_name", "staff_status")
    list_editable = ()

    @admin.display(description="Статус персонала", ordering="is_staff")
    def staff_status(self, user):
        return boolean_icon(user.is_staff)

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
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == "user_permissions":
            return localize_permission_choices(field)
        return field


@admin.register(Group, site=site)
class ManagedGroupAdmin(GroupAdmin):
    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == "permissions":
            return localize_permission_choices(field)
        return field

    def get_fields(self, request, obj=None):
        if obj is not None and not self.has_change_permission(request, obj):
            return ("name", "permission_summary")
        return super().get_fields(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and not self.has_change_permission(request, obj):
            return ("name", "permission_summary")
        return super().get_readonly_fields(request, obj)

    @admin.display(description="Права доступа")
    def permission_summary(self, group):
        return ", ".join(
            permission_label(permission)
            for permission in group.permissions.select_related("content_type")
        ) or self.get_empty_value_display()


class CatalogForm(forms.ModelForm):
    class Meta:
        labels = {
            "code": "Код",
            "name": "Название",
            "description": "Описание",
            "manufacturer": "Производитель",
        }


class InventoryAdmin(admin.ModelAdmin):
    def changelist_view(self, request, extra_context=None):
        context = {"title": capfirst(self.opts.verbose_name_plural)}
        context.update(extra_context or {})
        return super().changelist_view(request, extra_context=context)


class CatalogAdmin(InventoryAdmin):
    form = CatalogForm
    add_form_template = "inventory/admin/catalog_add.html"
    change_list_template = "inventory/admin/catalog_list.html"
    readonly_fields = ("created_at",)
    list_display = ("display_name", "active")
    list_filter = ("is_active",)
    search_fields = ("name",)

    @admin.display(description="Название", ordering="name")
    def display_name(self, entry):
        return entry.name

    @admin.display(description="Действует", ordering="is_active")
    def active(self, entry):
        return boolean_icon(entry.is_active)

    def add_view(self, request, form_url="", extra_context=None):
        context = {"title": "Добавление записи"}
        context.update(extra_context or {})
        return super().add_view(request, form_url, extra_context=context)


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
class FeedbackAdmin(InventoryAdmin):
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
