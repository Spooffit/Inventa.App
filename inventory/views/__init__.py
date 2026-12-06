from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.views.decorators.http import require_safe

from inventory import roles


@require_safe
@login_required
def dashboard(request):
    if roles.can_enter_admin(request.user):
        return redirect("admin:index")
    if roles.has_role(request.user, roles.SPECIALIST):
        return redirect("inventory:staff-equipment")
    if roles.has_role(request.user, roles.EMPLOYEE):
        return redirect("inventory:employee-equipment")
    raise PermissionDenied
