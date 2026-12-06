from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_http_methods, require_POST, require_safe,
)

from inventory import attachments, documents, forms, models, roles, services

from .equipment import download_equipment_attachment, render_equipment_card
from .forms import post_data, service_form


specialist = roles.role_required(roles.SPECIALIST)
LAYOUT = "inventory/staff/base.html"


@specialist
@require_safe
def equipment(request):
    entries = models.Equipment.objects.select_related(
        "model", "location", "assigned_to"
    ).order_by("inventory_number")
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if query:
        entries = entries.filter(
            Q(inventory_number__icontains=query) | Q(name__icontains=query)
        )
    if status in models.EquipmentStatus.values:
        entries = entries.filter(status=status)
    return render(request, "inventory/staff/equipment.html", {
        "title": "Реестр оборудования",
        "entries": entries,
        "query": query,
        "status": status,
        "statuses": models.EquipmentStatus.choices,
    })


@specialist
@permission_required("inventory.view_equipment", raise_exception=True)
@require_http_methods(["GET", "POST"])
@never_cache
def equipment_detail(request, pk):
    can_upload = request.user.has_perm("inventory.change_equipment")
    if request.method == "POST" and not can_upload:
        raise PermissionDenied
    entry = get_object_or_404(
        models.Equipment.objects.select_related("model", "location"), pk=pk
    )
    if request.method == "POST":
        form = forms.EquipmentAttachmentForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                attachments.save_attachment(
                    equipment=entry, uploaded_by=request.user,
                    uploaded_file=form.cleaned_data["file"],
                )
            except ValidationError as error:
                form.add_error("file", error)
            else:
                messages.success(request, "Файл добавлен.")
                return redirect("inventory:staff-equipment-detail", pk=pk)
    else:
        form = forms.EquipmentAttachmentForm() if can_upload else None

    return render_equipment_card(
        request, entry, layout=LAYOUT, back_route="inventory:staff-equipment",
        download_route="inventory:staff-equipment-attachment", form=form,
    )


@specialist
@permission_required("inventory.view_equipment", raise_exception=True)
@require_safe
@never_cache
def equipment_attachment(request, pk, attachment_pk):
    return download_equipment_attachment(
        models.Equipment.objects.all(), pk, attachment_pk
    )


@specialist
@require_http_methods(["GET", "POST"])
def register(request):
    return service_form(
        request, layout=LAYOUT,
        form=forms.EquipmentRegistrationForm(post_data(request)),
        title="Постановка на учёт", action=services.register_equipment,
        success_url=reverse("inventory:staff-equipment"),
        notice="Оборудование поставлено на учёт.",
    )


@specialist
@require_http_methods(["GET", "POST"])
def move(request, pk):
    entry = get_object_or_404(models.Equipment, pk=pk)
    return service_form(
        request, layout=LAYOUT, form=forms.DestinationForm(post_data(request)),
        title=f"Перемещение · {entry.inventory_number}",
        action=services.move_equipment, equipment_id=entry.pk,
        success_url=reverse("inventory:staff-equipment"),
        notice="Перемещение проведено.",
    )


@specialist
@require_http_methods(["GET", "POST"])
def retire(request, pk):
    entry = get_object_or_404(models.Equipment, pk=pk)
    return service_form(
        request, layout=LAYOUT, form=forms.ReasonForm(post_data(request)),
        title=f"Списание · {entry.inventory_number}",
        action=services.retire_equipment, equipment_id=entry.pk,
        success_url=reverse("inventory:staff-equipment"),
        notice="Оборудование списано.",
    )


@specialist
@require_safe
def journal(request):
    entries = services.operation_history(actor=request.user)
    query = request.GET.get("q", "").strip()
    kind = request.GET.get("kind", "")
    if query:
        entries = entries.filter(
            Q(equipment__inventory_number__icontains=query)
            | Q(equipment__name__icontains=query)
        )
    if kind in models.OperationKind.values:
        entries = entries.filter(kind=kind)
    return render(request, "inventory/journal.html", {
        "layout": LAYOUT,
        "act_route": "inventory:staff-act",
        "act_download_route": "inventory:staff-act-download",
        "title": "Журнал операций",
        "entries": entries,
        "query": query,
        "kind": kind,
        "kinds": models.OperationKind.choices,
    })


@specialist
@require_safe
def requests(request):
    entries = models.EquipmentRequest.objects.select_related(
        "requested_by", "requested_model", "equipment"
    ).order_by("-created_at", "-pk")
    status = request.GET.get("status", "")
    if status in models.RequestStatus.values:
        entries = entries.filter(status=status)
    return render(request, "inventory/requests.html", {
        "title": "Входящие заявки", "layout": LAYOUT, "entries": entries,
        "staff": True, "status": status,
        "statuses": models.RequestStatus.choices,
    })


@specialist
@require_http_methods(["GET", "POST"])
def fulfill(request, pk):
    entry = get_object_or_404(models.EquipmentRequest, pk=pk)
    data = post_data(request)
    if entry.kind == models.RequestKind.ISSUE:
        form = forms.FulfillIssueForm(data, model_id=entry.requested_model_id)
        action = services.issue_equipment
    else:
        form = forms.DestinationForm(data)
        action = services.return_equipment
    return service_form(
        request, layout=LAYOUT, form=form, action=action, request_id=entry.pk,
        title=f"{entry.get_kind_display()} · {entry.subject}",
        success_url=reverse("inventory:staff-requests"),
        notice="Заявка исполнена. Операция добавлена в журнал.",
    )


@specialist
@require_http_methods(["GET", "POST"])
def reject(request, pk):
    entry = get_object_or_404(models.EquipmentRequest, pk=pk)
    return service_form(
        request, layout=LAYOUT, form=forms.ReasonForm(post_data(request)),
        title=f"Отклонить заявку · {entry.subject}",
        action=services.reject_request, request_id=entry.pk,
        success_url=reverse("inventory:staff-requests"),
        notice="Заявка отклонена.",
    )


@specialist
@require_safe
def inventories(request):
    entries = models.Inventory.objects.select_related(
        "location", "opened_by"
    ).order_by("-opened_at", "-pk")
    return render(request, "inventory/staff/inventories.html", {
        "title": "Инвентаризации", "entries": entries,
    })


@specialist
@require_http_methods(["GET", "POST"])
def open_inventory(request):
    return service_form(
        request, layout=LAYOUT, form=forms.InventoryForm(post_data(request)),
        title="Открыть ведомость", action=services.open_inventory,
        success_url=reverse("inventory:staff-inventories"),
        notice="Ведомость открыта.",
    )


@specialist
@require_safe
def inventory(request, pk):
    entry = get_object_or_404(
        models.Inventory.objects.select_related("location"), pk=pk
    )
    items = entry.inventoryitem_set.select_related("checked_by").order_by(
        "inventory_number_at_open", "pk"
    )
    return render(request, "inventory/staff/inventory.html", {
        "title": entry.title, "entry": entry, "items": items,
    })


@specialist
@require_http_methods(["GET", "POST"])
def record_item(request, pk, item_pk):
    item = get_object_or_404(models.InventoryItem, pk=item_pk, inventory_id=pk)
    initial = {"note": item.note}
    if item.result != models.InventoryResult.PENDING:
        initial["result"] = item.result
    return service_form(
        request, layout=LAYOUT,
        form=forms.InventoryResultForm(post_data(request), initial=initial),
        title=f"Проверить · {item.inventory_number_at_open}",
        action=services.record_inventory_result,
        inventory_id=pk, item_id=item.pk,
        success_url=reverse("inventory:staff-inventory", args=[pk]),
        notice="Результат проверки сохранён.",
    )


@specialist
@require_POST
def close_inventory(request, pk):
    get_object_or_404(models.Inventory, pk=pk)
    try:
        services.close_inventory(actor=request.user, inventory_id=pk)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, "Ведомость закрыта.")
    return redirect("inventory:staff-inventory", pk=pk)


def _transfer_act(actor, pk):
    return get_object_or_404(
        services.operation_history(actor=actor), pk=pk,
        kind__in=documents.ACT_KINDS,
    )


@specialist
@require_safe
def act(request, pk):
    entry = _transfer_act(request.user, pk)
    return render(request, "inventory/act.html", {
        "layout": LAYOUT, "title": f"Акт передачи №{entry.pk}", "entry": entry,
        "act_download_route": "inventory:staff-act-download",
    })


@specialist
@require_safe
@never_cache
def download_act(request, pk):
    return documents.transfer_act_download(_transfer_act(request.user, pk))


@specialist
@permission_required("inventory.view_inventory", raise_exception=True)
@require_safe
@never_cache
def download_inventory(request, pk):
    entry = get_object_or_404(
        models.Inventory.objects.select_related(
            "location", "opened_by", "closed_by"
        ),
        pk=pk, status=models.InventoryStatus.CLOSED,
    )
    return documents.inventory_download(entry)
