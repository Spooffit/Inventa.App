from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


ADMINISTRATOR = "Администратор"
SPECIALIST = "Специалист по учёту"
EMPLOYEE = "Сотрудник"

ROLE_PERMISSIONS = {
    ADMINISTRATOR: {
        "auth.add_user", "auth.change_user",
        "auth.view_user", "auth.view_group",
        "inventory.view_feedbackmessage", "inventory.change_feedbackmessage",
        *(
            f"inventory.{action}_{model}"
            for model in (
                "department", "location", "equipmentcategory", "equipmentmodel"
            )
            for action in ("add", "change", "view")
        ),
    },
    SPECIALIST: {
        "inventory.view_equipment", "inventory.add_equipment",
        "inventory.change_equipment", "inventory.view_equipmentrequest",
        "inventory.change_equipmentrequest",
        "inventory.view_equipmentoperation",
        "inventory.view_inventory", "inventory.add_inventory",
        "inventory.change_inventory", "inventory.view_inventoryitem",
        "inventory.change_inventoryitem",
    },
    EMPLOYEE: {
        "inventory.view_equipment", "inventory.add_equipmentrequest",
        "inventory.view_equipmentrequest", "inventory.view_equipmentoperation",
    },
}


def has_role(user, role):
    return user.is_authenticated and user.is_active and user.groups.filter(
        name=role
    ).exists()


def can_enter_admin(user):
    return user.is_active and user.is_staff and (
        user.is_superuser or has_role(user, ADMINISTRATOR)
    )


def role_required(role):
    def decorate(view):
        @login_required
        @wraps(view)
        def guarded(request, *args, **kwargs):
            if not has_role(request.user, role):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return guarded

    return decorate
