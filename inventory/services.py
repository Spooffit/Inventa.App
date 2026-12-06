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
