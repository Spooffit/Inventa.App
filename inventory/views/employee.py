from django.contrib.auth.decorators import permission_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from inventory import documents, forms, models, roles, services

from .equipment import (
    assigned_equipment, download_equipment_attachment, render_equipment_card,
)
from .forms import post_data, service_form


employee = roles.role_required(roles.EMPLOYEE)
LAYOUT = "inventory/employee/base.html"


def own_operations(user):
    return services.operation_history(actor=user).filter(
        Q(from_assignee=user) | Q(to_assignee=user)
    )


def own_acts(user):
    return own_operations(user).filter(
        kind__in=documents.ACT_KINDS
    )


@employee
@require_safe
def equipment(request):
    entries = assigned_equipment(request.user).select_related(
        "location", "model"
    ).order_by("inventory_number")
    return render(request, "inventory/employee/equipment.html", {
        "title": "Моё оборудование", "entries": entries,
    })


@employee
@permission_required("inventory.view_equipment", raise_exception=True)
@require_safe
@never_cache
def equipment_detail(request, pk):
    entry = get_object_or_404(
        assigned_equipment(request.user).select_related("model", "location"),
        pk=pk,
    )
    return render_equipment_card(
        request, entry, layout=LAYOUT,
        back_route="inventory:employee-equipment",
        download_route="inventory:employee-equipment-attachment",
    )


@employee
@permission_required("inventory.view_equipment", raise_exception=True)
@require_safe
@never_cache
def equipment_attachment(request, pk, attachment_pk):
    return download_equipment_attachment(
        assigned_equipment(request.user), pk, attachment_pk
    )


@employee
@require_safe
def requests(request):
    entries = models.EquipmentRequest.objects.filter(
        requested_by=request.user
    ).select_related("requested_model", "equipment").order_by(
        "-created_at", "-pk"
    )
    return render(request, "inventory/requests.html", {
        "title": "Мои заявки", "layout": LAYOUT, "entries": entries,
    })


@employee
@require_safe
def new_request(request):
    return render(request, "inventory/employee/new_request.html", {
        "title": "Новая заявка",
    })


@employee
@require_http_methods(["GET", "POST"])
def issue_request(request):
    return service_form(
        request, layout=LAYOUT,
        form=forms.IssueRequestForm(post_data(request)),
        title="Заявка на выдачу", action=services.submit_issue_request,
        success_url=reverse("inventory:employee-requests"),
        notice="Заявка на выдачу отправлена.",
    )


@employee
@require_http_methods(["GET", "POST"])
def return_request(request):
    return service_form(
        request, layout=LAYOUT, title="Заявка на возврат",
        form=forms.ReturnRequestForm(
            post_data(request), employee=request.user
        ),
        action=services.submit_return_request,
        success_url=reverse("inventory:employee-requests"),
        notice="Заявка на возврат отправлена.",
    )


@employee
@require_safe
def history(request):
    return render(request, "inventory/journal.html", {
        "layout": LAYOUT, "title": "Моя история операций",
        "act_route": "inventory:employee-act",
        "act_download_route": "inventory:employee-act-download",
        "entries": own_operations(request.user),
    })


@employee
@require_safe
def acts(request):
    return render(request, "inventory/employee/acts.html", {
        "title": "Мои акты", "entries": own_acts(request.user),
    })


@employee
@require_safe
def act(request, pk):
    entry = get_object_or_404(own_acts(request.user), pk=pk)
    return render(request, "inventory/act.html", {
        "layout": LAYOUT, "title": f"Акт передачи №{entry.pk}", "entry": entry,
        "act_download_route": "inventory:employee-act-download",
    })


@employee
@require_safe
@never_cache
def download_act(request, pk):
    entry = get_object_or_404(own_acts(request.user), pk=pk)
    return documents.transfer_act_download(entry)
