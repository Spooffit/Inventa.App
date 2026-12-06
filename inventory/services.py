from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from . import models


def _require_permission(actor, codename):
    if not actor.is_active or not actor.has_perm(f"inventory.{codename}"):
        raise PermissionDenied("Недостаточно прав для этой операции.")


def _active_equipment_model(model_id):
    model = models.EquipmentModel.objects.select_related("category").get(
        pk=model_id
    )
    if not model.is_active or not model.category.is_active:
        raise ValidationError(
            "Модель недоступна для выбора.", code="inactive_model"
        )
    return model


def _active_location(location_id, *, lock=False):
    locations = models.Location.objects.select_related("department")
    if lock:
        # Serialize openings without blocking FK references to this place.
        locations = locations.select_for_update(of=("self",), no_key=True)
    location = locations.get(pk=location_id)
    if not location.is_active or not location.department.is_active:
        raise ValidationError(
            "Место недоступно для выбора.", code="inactive_location"
        )
    return location


def _insert(instance):
    instance.full_clean(validate_unique=False, validate_constraints=False)
    instance.save(force_insert=True)
    return instance


@transaction.atomic
def register_equipment(
    *,
    actor,
    inventory_number,
    name,
    model_id,
    location_id,
    condition=models.EquipmentCondition.WORKING,
    serial_number=None,
):
    _require_permission(actor, "add_equipment")
    model = _active_equipment_model(model_id)
    location = _active_location(location_id)
    equipment = models.Equipment(
        inventory_number=inventory_number,
        name=(name or "").strip(),
        model=model,
        location=location,
        condition=condition,
        serial_number=serial_number,
    )
    try:
        _insert(equipment)
    except IntegrityError as error:
        constraint = error.__cause__.diag.constraint_name
        if constraint != "equipment_inventory_number_key":
            raise
        raise ValidationError(
            "Инвентарный номер уже используется.",
            code="inventory_number_in_use",
        ) from error
    models.EquipmentOperation.objects.create(
        equipment=equipment,
        kind=models.OperationKind.REGISTER,
        performed_by=actor,
        performed_at=equipment.registered_at,
        to_location=location,
    )
    return equipment


def submit_issue_request(*, actor, model_id, subject, description=None):
    _require_permission(actor, "add_equipmentrequest")
    model = _active_equipment_model(model_id)
    return _insert(models.EquipmentRequest(
        kind=models.RequestKind.ISSUE,
        requested_by=actor,
        requested_model=model,
        subject=(subject or "").strip(),
        description=description,
    ))


@transaction.atomic
def submit_return_request(*, actor, equipment_id, subject, description=None):
    _require_permission(actor, "add_equipmentrequest")
    equipment = models.Equipment.objects.select_for_update().get(
        pk=equipment_id
    )
    _require_assignment(equipment, actor.pk)
    if models.EquipmentRequest.objects.filter(
        equipment=equipment,
        kind=models.RequestKind.RETURN,
        status=models.RequestStatus.PENDING,
    ).exists():
        raise ValidationError(
            "Заявка на возврат уже подана.", code="return_pending"
        )
    return _insert(models.EquipmentRequest(
        kind=models.RequestKind.RETURN,
        requested_by=actor,
        equipment=equipment,
        subject=(subject or "").strip(),
        description=description,
    ))


def _require_assignment(equipment, user_id):
    if (
        equipment.status != models.EquipmentStatus.ISSUED
        or equipment.assigned_to_id != user_id
    ):
        raise ValidationError(
            "Оборудование не закреплено за заявителем.", code="not_assigned"
        )


def _pending_request(request_id):
    request = models.EquipmentRequest.objects.select_for_update().get(
        pk=request_id
    )
    if request.status != models.RequestStatus.PENDING:
        raise ValidationError("Заявка уже закрыта.", code="request_closed")
    return request


def _require_request_kind(request, kind):
    if request.kind != kind:
        raise ValidationError(
            "Вид заявки не соответствует операции.",
            code="invalid_request_kind",
        )


def _decide_request(request, *, actor, status, decided_at, note=None):
    request.status = status
    request.decided_by = actor
    request.decided_at = decided_at
    request.decision_note = note
    request.save(
        update_fields=["status", "decided_by", "decided_at", "decision_note"]
    )


def _conduct_operation(
    *,
    equipment,
    actor,
    kind,
    status,
    destination_id,
    assignee_id,
    request=None,
    reason=None,
):
    operation = models.EquipmentOperation(
        equipment=equipment,
        request=request,
        kind=kind,
        performed_by=actor,
        from_location_id=equipment.location_id,
        to_location_id=destination_id,
        from_assignee_id=equipment.assigned_to_id,
        to_assignee_id=assignee_id,
        reason=reason,
    )
    equipment.status = status
    equipment.assigned_to_id = assignee_id
    if destination_id is not None:
        equipment.location_id = destination_id
    equipment.save(update_fields=["status", "assigned_to", "location"])
    operation.save(force_insert=True)
    if request is not None:
        _decide_request(
            request,
            actor=actor,
            status=models.RequestStatus.FULFILLED,
            decided_at=operation.performed_at,
        )
    return operation


@transaction.atomic
def issue_equipment(*, actor, request_id, equipment_id, destination_id):
    _require_permission(actor, "change_equipmentrequest")
    _require_permission(actor, "change_equipment")
    request = _pending_request(request_id)
    _require_request_kind(request, models.RequestKind.ISSUE)
    equipment = models.Equipment.objects.select_for_update().get(
        pk=equipment_id
    )
    if equipment.model_id != request.requested_model_id:
        raise ValidationError(
            "Единица не относится к запрошенной модели.", code="wrong_model"
        )
    if (
        equipment.status != models.EquipmentStatus.STORED
        or equipment.condition != models.EquipmentCondition.WORKING
    ):
        raise ValidationError(
            "К выдаче доступно исправное оборудование на хранении.",
            code="equipment_unavailable",
        )
    if not request.requested_by.is_active:
        raise ValidationError(
            "Учётная запись заявителя отключена.", code="inactive_requester"
        )
    _active_equipment_model(request.requested_model_id)
    destination = _active_location(destination_id)
    return _conduct_operation(
        equipment=equipment,
        actor=actor,
        kind=models.OperationKind.ISSUE,
        status=models.EquipmentStatus.ISSUED,
        destination_id=destination.pk,
        assignee_id=request.requested_by_id,
        request=request,
    )


@transaction.atomic
def return_equipment(*, actor, request_id, destination_id):
    _require_permission(actor, "change_equipmentrequest")
    _require_permission(actor, "change_equipment")
    request = _pending_request(request_id)
    _require_request_kind(request, models.RequestKind.RETURN)
    equipment = models.Equipment.objects.select_for_update().get(
        pk=request.equipment_id
    )
    _require_assignment(equipment, request.requested_by_id)
    destination = _active_location(destination_id)
    return _conduct_operation(
        equipment=equipment,
        actor=actor,
        kind=models.OperationKind.RETURN,
        status=models.EquipmentStatus.STORED,
        destination_id=destination.pk,
        assignee_id=None,
        request=request,
    )


@transaction.atomic
def reject_request(*, actor, request_id, reason):
    _require_permission(actor, "change_equipmentrequest")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError(
            "Укажите причину отказа.", code="rejection_reason_required"
        )
    request = _pending_request(request_id)
    _decide_request(
        request,
        actor=actor,
        status=models.RequestStatus.REJECTED,
        decided_at=timezone.now(),
        note=reason,
    )
    return request


@transaction.atomic
def move_equipment(*, actor, equipment_id, destination_id):
    _require_permission(actor, "change_equipment")
    equipment = models.Equipment.objects.select_for_update().get(
        pk=equipment_id
    )
    if equipment.status == models.EquipmentStatus.RETIRED:
        raise ValidationError(
            "Списанное оборудование недоступно для перемещения.",
            code="equipment_retired",
        )
    destination = _active_location(destination_id)
    if equipment.location_id == destination.pk:
        raise ValidationError(
            "Выберите другое место размещения.", code="same_location"
        )
    return _conduct_operation(
        equipment=equipment,
        actor=actor,
        kind=models.OperationKind.MOVE,
        status=equipment.status,
        destination_id=destination.pk,
        assignee_id=equipment.assigned_to_id,
    )


@transaction.atomic
def retire_equipment(*, actor, equipment_id, reason):
    _require_permission(actor, "change_equipment")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError(
            "Укажите основание списания.", code="retirement_reason_required"
        )
    equipment = models.Equipment.objects.select_for_update().get(
        pk=equipment_id
    )
    if equipment.status == models.EquipmentStatus.RETIRED:
        raise ValidationError(
            "Оборудование уже списано.", code="equipment_retired"
        )
    if equipment.status == models.EquipmentStatus.ISSUED:
        raise ValidationError(
            "Перед списанием оформите возврат.", code="equipment_issued"
        )
    return _conduct_operation(
        equipment=equipment,
        actor=actor,
        kind=models.OperationKind.RETIRE,
        status=models.EquipmentStatus.RETIRED,
        destination_id=None,
        assignee_id=None,
        reason=reason,
    )


def operation_history(*, actor, equipment_id=None):
    _require_permission(actor, "view_equipmentoperation")
    operations = models.EquipmentOperation.objects.all()
    if not actor.has_perm("inventory.change_equipment"):
        operations = operations.filter(
            Q(from_assignee=actor) | Q(to_assignee=actor)
        )
    if equipment_id is not None:
        operations = operations.filter(equipment_id=equipment_id)
    return operations.select_related(
        "equipment", "performed_by", "from_location", "to_location",
        "from_assignee", "to_assignee",
    ).order_by("-performed_at", "-pk")


@transaction.atomic
def open_inventory(*, actor, location_id, title, note=None):
    _require_permission(actor, "add_inventory")
    location = _active_location(location_id, lock=True)
    if models.Inventory.objects.filter(
        location=location, status=models.InventoryStatus.OPEN
    ).exists():
        raise ValidationError(
            "Для этого места уже открыта ведомость.", code="inventory_open"
        )
    inventory = _insert(models.Inventory(
        location=location,
        title=(title or "").strip(),
        note=note,
        opened_by=actor,
    ))
    snapshot = models.Equipment.objects.filter(location=location).exclude(
        status=models.EquipmentStatus.RETIRED
    ).values_list("pk", "inventory_number", "name")
    models.InventoryItem.objects.bulk_create([
        models.InventoryItem(
            inventory=inventory,
            equipment_id=equipment_id,
            inventory_number_at_open=number,
            equipment_name_at_open=name,
        )
        for equipment_id, number, name in snapshot
    ])
    return inventory


def _open_inventory_for_update(inventory_id):
    inventory = models.Inventory.objects.select_for_update().get(
        pk=inventory_id
    )
    if inventory.status != models.InventoryStatus.OPEN:
        raise ValidationError(
            "Ведомость уже закрыта.", code="inventory_closed"
        )
    return inventory


@transaction.atomic
def record_inventory_result(
    *, actor, inventory_id, item_id, result, note=None
):
    _require_permission(actor, "change_inventoryitem")
    if result not in (
        models.InventoryResult.FOUND, models.InventoryResult.MISSING
    ):
        raise ValidationError(
            "Отметьте наличие или отсутствие оборудования.",
            code="invalid_inventory_result",
        )
    inventory = _open_inventory_for_update(inventory_id)
    item = models.InventoryItem.objects.get(pk=item_id, inventory=inventory)
    item.result = result
    item.note = note
    item.checked_by = actor
    item.checked_at = timezone.now()
    item.save(update_fields=["result", "note", "checked_by", "checked_at"])
    return item


@transaction.atomic
def close_inventory(*, actor, inventory_id):
    _require_permission(actor, "change_inventory")
    inventory = _open_inventory_for_update(inventory_id)
    if models.InventoryItem.objects.filter(
        inventory=inventory, result=models.InventoryResult.PENDING
    ).exists():
        raise ValidationError(
            "Отметьте результат проверки по каждой строке.",
            code="inventory_unchecked",
        )
    inventory.status = models.InventoryStatus.CLOSED
    inventory.closed_by = actor
    inventory.closed_at = timezone.now()
    inventory.save(update_fields=["status", "closed_by", "closed_at"])
    return inventory
