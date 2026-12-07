from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.lookups import GreaterThanOrEqual, LessThanOrEqual
from django.utils import timezone

from .fields import UpperCodeField


NONBLANK = r"\S"
ATTACHMENT_MAX_BYTES = 2 * 1024 * 1024


class EquipmentStatus(models.TextChoices):
    STORED = "stored", "На хранении"
    ISSUED = "issued", "Выдано"
    RETIRED = "retired", "Списано"


class EquipmentCondition(models.TextChoices):
    WORKING = "working", "Исправно"
    NEEDS_REPAIR = "needs_repair", "Требует ремонта"
    UNSERVICEABLE = "unserviceable", "Неисправно"


class RequestKind(models.TextChoices):
    ISSUE = "issue", "Выдача"
    RETURN = "return", "Возврат"


class RequestStatus(models.TextChoices):
    PENDING = "pending", "На рассмотрении"
    FULFILLED = "fulfilled", "Исполнена"
    REJECTED = "rejected", "Отклонена"


class OperationKind(models.TextChoices):
    REGISTER = "register", "Постановка на учёт"
    ISSUE = "issue", "Выдача"
    RETURN = "return", "Возврат"
    MOVE = "move", "Перемещение"
    RETIRE = "retire", "Списание"


class InventoryStatus(models.TextChoices):
    OPEN = "open", "Открыта"
    CLOSED = "closed", "Закрыта"


class InventoryResult(models.TextChoices):
    PENDING = "pending", "Ожидает проверки"
    FOUND = "found", "В наличии"
    MISSING = "missing", "Не найдено"


class AttachmentType(models.TextChoices):
    JPEG = "image/jpeg", "JPEG"
    PNG = "image/png", "PNG"
    PDF = "application/pdf", "PDF"


class FeedbackStatus(models.TextChoices):
    NEW = "new", "Новое"
    HANDLED = "handled", "Обработано"
    ARCHIVED = "archived", "В архиве"


class EquipmentCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(null=True, blank=True)
    is_active = models.BooleanField("Действует", default=True)
    created_at = models.DateTimeField("Создано", default=timezone.now)

    class Meta:
        verbose_name = "категория оборудования"
        verbose_name_plural = "категории оборудования"
        db_table = "equipment_categories"
        constraints = [
            models.CheckConstraint(
                condition=Q(name__regex=NONBLANK), name="category_name_filled"
            ),
        ]

    def __str__(self):
        return self.name


class EquipmentModel(models.Model):
    category = models.ForeignKey(
        EquipmentCategory, on_delete=models.PROTECT, verbose_name="Категория"
    )
    manufacturer = models.CharField(max_length=100)
    name = models.CharField(max_length=120)
    description = models.TextField(null=True, blank=True)
    is_active = models.BooleanField("Действует", default=True)
    created_at = models.DateTimeField("Создано", default=timezone.now)

    class Meta:
        verbose_name = "модель оборудования"
        verbose_name_plural = "модели оборудования"
        db_table = "equipment_models"
        constraints = [
            models.UniqueConstraint(
                fields=["manufacturer", "name"],
                name="model_manufacturer_name_unique",
            ),
            models.CheckConstraint(
                condition=Q(
                    manufacturer__regex=NONBLANK, name__regex=NONBLANK
                ),
                name="model_names_filled",
            ),
        ]

    def __str__(self):
        return f"{self.manufacturer} {self.name}"


class Department(models.Model):
    code = UpperCodeField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(null=True, blank=True)
    is_active = models.BooleanField("Действует", default=True)
    created_at = models.DateTimeField("Создано", default=timezone.now)

    class Meta:
        verbose_name = "подразделение"
        verbose_name_plural = "подразделения"
        db_table = "departments"
        constraints = [
            models.CheckConstraint(
                condition=Q(code__regex=NONBLANK, name__regex=NONBLANK),
                name="department_identity_filled",
            ),
        ]

    def __str__(self):
        return self.name


class Location(models.Model):
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, db_index=False,
        verbose_name="Подразделение"
    )
    code = UpperCodeField(max_length=32)
    name = models.CharField(max_length=120)
    description = models.TextField(null=True, blank=True)
    is_active = models.BooleanField("Действует", default=True)
    created_at = models.DateTimeField("Создано", default=timezone.now)

    class Meta:
        verbose_name = "место размещения"
        verbose_name_plural = "места размещения"
        db_table = "locations"
        constraints = [
            models.UniqueConstraint(
                fields=["department", "code"],
                name="location_department_code_unique",
            ),
            models.CheckConstraint(
                condition=Q(code__regex=NONBLANK, name__regex=NONBLANK),
                name="location_identity_filled",
            ),
        ]

    def __str__(self):
        return self.name


class Equipment(models.Model):
    inventory_number = UpperCodeField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    model = models.ForeignKey(EquipmentModel, on_delete=models.PROTECT)
    serial_number = models.CharField(max_length=100, null=True, blank=True)
    location = models.ForeignKey(
        Location, on_delete=models.PROTECT, db_index=False
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_equipment",
    )
    status = models.CharField(
        max_length=16, choices=EquipmentStatus, default=EquipmentStatus.STORED
    )
    condition = models.CharField(
        max_length=20,
        choices=EquipmentCondition,
        default=EquipmentCondition.WORKING,
    )
    registered_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "единица оборудования"
        verbose_name_plural = "единицы оборудования"
        db_table = "equipment"
        indexes = [
            models.Index(
                fields=["location", "status"],
                name="equipment_location_status_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    inventory_number__regex=NONBLANK, name__regex=NONBLANK
                ),
                name="equipment_identity_filled",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status=EquipmentStatus.ISSUED, assigned_to__isnull=False)
                    | Q(
                        status__in=[
                            EquipmentStatus.STORED, EquipmentStatus.RETIRED
                        ],
                        assigned_to__isnull=True,
                    )
                ),
                name="equipment_assignment_valid",
            ),
            models.CheckConstraint(
                condition=Q(condition__in=EquipmentCondition.values),
                name="equipment_condition_valid",
            ),
        ]

    def __str__(self):
        return f"{self.inventory_number} — {self.name}"


class EquipmentRequest(models.Model):
    subject = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=RequestKind)
    status = models.CharField(
        max_length=16, choices=RequestStatus, default=RequestStatus.PENDING
    )
    requested_model = models.ForeignKey(
        EquipmentModel, on_delete=models.PROTECT, null=True, blank=True
    )
    equipment = models.ForeignKey(
        Equipment, on_delete=models.PROTECT, null=True, blank=True
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        db_index=False,
        related_name="equipment_requests",
    )
    description = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decided_equipment_requests",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(null=True, blank=True)

    class Meta:
        verbose_name = "заявка на оборудование"
        verbose_name_plural = "заявки на оборудование"
        db_table = "equipment_requests"
        indexes = [
            models.Index(
                fields=["requested_by", "-created_at"],
                name="request_author_created_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(subject__regex=NONBLANK),
                name="request_subject_filled",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        kind=RequestKind.ISSUE,
                        requested_model__isnull=False,
                        equipment__isnull=True,
                    )
                    | Q(
                        kind=RequestKind.RETURN,
                        requested_model__isnull=True,
                        equipment__isnull=False,
                    )
                ),
                name="request_target_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status=RequestStatus.PENDING,
                        decided_by__isnull=True,
                        decided_at__isnull=True,
                        decision_note__isnull=True,
                    )
                    | Q(
                        status__in=[
                            RequestStatus.FULFILLED, RequestStatus.REJECTED
                        ],
                        decided_by__isnull=False,
                        decided_at__isnull=False,
                    )
                ),
                name="request_decision_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(status=RequestStatus.REJECTED)
                    | Q(
                        decision_note__isnull=False,
                        decision_note__regex=NONBLANK,
                    )
                ),
                name="request_rejection_note_required",
            ),
            models.UniqueConstraint(
                fields=["equipment"],
                condition=Q(
                    kind=RequestKind.RETURN, status=RequestStatus.PENDING
                ),
                name="one_pending_return_per_equipment",
            ),
        ]

    def __str__(self):
        return self.subject


class EquipmentOperation(models.Model):
    equipment = models.ForeignKey(
        Equipment, on_delete=models.PROTECT, db_index=False
    )
    request = models.OneToOneField(
        EquipmentRequest,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="operation",
    )
    kind = models.CharField(max_length=16, choices=OperationKind)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_equipment_operations",
    )
    performed_at = models.DateTimeField(default=timezone.now)
    from_location = models.ForeignKey(
        Location, on_delete=models.PROTECT, null=True, blank=True,
        related_name="departing_operations",
    )
    to_location = models.ForeignKey(
        Location, on_delete=models.PROTECT, null=True, blank=True,
        related_name="arriving_operations",
    )
    from_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="released_equipment_operations",
    )
    to_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="received_equipment_operations",
    )
    reason = models.TextField(null=True, blank=True)

    class Meta:
        verbose_name = "операция учёта"
        verbose_name_plural = "операции учёта"
        db_table = "equipment_operations"
        indexes = [
            models.Index(
                fields=["equipment", "-performed_at"],
                name="operation_equipment_time_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        kind=OperationKind.REGISTER,
                        request__isnull=True,
                        from_location__isnull=True,
                        to_location__isnull=False,
                        from_assignee__isnull=True,
                        to_assignee__isnull=True,
                    )
                    | Q(
                        kind=OperationKind.ISSUE,
                        request__isnull=False,
                        from_location__isnull=False,
                        to_location__isnull=False,
                        from_assignee__isnull=True,
                        to_assignee__isnull=False,
                    )
                    | Q(
                        kind=OperationKind.RETURN,
                        request__isnull=False,
                        from_location__isnull=False,
                        to_location__isnull=False,
                        from_assignee__isnull=False,
                        to_assignee__isnull=True,
                    )
                    | (
                        Q(
                            kind=OperationKind.MOVE,
                            request__isnull=True,
                            from_location__isnull=False,
                            to_location__isnull=False,
                        )
                        & ~Q(from_location=F("to_location"))
                        & (
                            Q(
                                from_assignee__isnull=True,
                                to_assignee__isnull=True,
                            )
                            | Q(
                                from_assignee__isnull=False,
                                to_assignee__isnull=False,
                                from_assignee=F("to_assignee"),
                            )
                        )
                    )
                    | Q(
                        kind=OperationKind.RETIRE,
                        request__isnull=True,
                        from_location__isnull=False,
                        to_location__isnull=True,
                        from_assignee__isnull=True,
                        to_assignee__isnull=True,
                    )
                ),
                name="operation_shape_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(kind=OperationKind.RETIRE)
                    | Q(reason__isnull=False, reason__regex=NONBLANK)
                ),
                name="operation_retirement_reason_required",
            ),
            models.UniqueConstraint(
                fields=["equipment"],
                condition=Q(kind=OperationKind.REGISTER),
                name="one_registration_per_equipment",
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} — {self.equipment.inventory_number}"


class Inventory(models.Model):
    title = models.CharField(max_length=120)
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    status = models.CharField(
        max_length=12, choices=InventoryStatus, default=InventoryStatus.OPEN
    )
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="opened_inventories",
    )
    opened_at = models.DateTimeField(default=timezone.now)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closed_inventories",
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(null=True, blank=True)

    class Meta:
        verbose_name = "инвентаризация"
        verbose_name_plural = "инвентаризации"
        db_table = "inventories"
        constraints = [
            models.CheckConstraint(
                condition=Q(title__regex=NONBLANK),
                name="inventory_title_filled",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status=InventoryStatus.OPEN,
                        closed_by__isnull=True,
                        closed_at__isnull=True,
                    )
                    | Q(
                        status=InventoryStatus.CLOSED,
                        closed_by__isnull=False,
                        closed_at__isnull=False,
                        closed_at__gte=F("opened_at"),
                    )
                ),
                name="inventory_closure_valid",
            ),
            models.UniqueConstraint(
                fields=["location"],
                condition=Q(status=InventoryStatus.OPEN),
                name="one_open_inventory_per_location",
            ),
        ]

    def __str__(self):
        return self.title


class InventoryItem(models.Model):
    inventory = models.ForeignKey(
        Inventory, on_delete=models.PROTECT, db_index=False
    )
    equipment = models.ForeignKey(Equipment, on_delete=models.PROTECT)
    inventory_number_at_open = models.CharField(max_length=40)
    equipment_name_at_open = models.CharField(max_length=120)
    result = models.CharField(
        max_length=12, choices=InventoryResult, default=InventoryResult.PENDING
    )
    note = models.TextField(null=True, blank=True)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="checked_inventory_items",
    )
    checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "позиция ведомости"
        verbose_name_plural = "позиции ведомости"
        db_table = "inventory_items"
        constraints = [
            models.UniqueConstraint(
                fields=["inventory", "equipment"],
                name="inventory_equipment_unique",
            ),
            models.CheckConstraint(
                condition=Q(
                    inventory_number_at_open__regex=NONBLANK,
                    equipment_name_at_open__regex=NONBLANK,
                ),
                name="inventory_snapshot_filled",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        result=InventoryResult.PENDING,
                        checked_by__isnull=True,
                        checked_at__isnull=True,
                    )
                    | Q(
                        result__in=[
                            InventoryResult.FOUND, InventoryResult.MISSING
                        ],
                        checked_by__isnull=False,
                        checked_at__isnull=False,
                    )
                ),
                name="inventory_item_check_valid",
            ),
        ]

    def __str__(self):
        return self.equipment_name_at_open


class EquipmentAttachment(models.Model):
    equipment = models.ForeignKey(Equipment, on_delete=models.PROTECT)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=32, choices=AttachmentType)
    content = models.BinaryField(max_length=ATTACHMENT_MAX_BYTES)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="uploaded_equipment_attachments",
    )
    uploaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "вложение к оборудованию"
        verbose_name_plural = "вложения к оборудованию"
        db_table = "equipment_attachments"
        constraints = [
            models.CheckConstraint(
                condition=Q(original_name__regex=NONBLANK),
                name="attachment_name_filled",
            ),
            models.CheckConstraint(
                condition=(
                    Q(content_type__in=AttachmentType.values)
                    & GreaterThanOrEqual(
                        models.Func(
                            "content",
                            function="OCTET_LENGTH",
                            output_field=models.IntegerField(),
                        ),
                        1,
                    )
                    & LessThanOrEqual(
                        models.Func(
                            "content",
                            function="OCTET_LENGTH",
                            output_field=models.IntegerField(),
                        ),
                        ATTACHMENT_MAX_BYTES,
                    )
                ),
                name="attachment_content_valid",
            ),
        ]

    def __str__(self):
        return self.original_name


class FeedbackMessage(models.Model):
    subject = models.CharField("Тема", max_length=120)
    sender_name = models.CharField("Имя отправителя", max_length=120)
    email = models.EmailField("Электронная почта", max_length=254)
    message = models.TextField("Сообщение")
    status = models.CharField(
        "Статус", max_length=12, choices=FeedbackStatus, default=FeedbackStatus.NEW
    )
    submitted_at = models.DateTimeField("Отправлено", default=timezone.now)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="handled_feedback_messages",
        verbose_name="Обработал",
    )
    handled_at = models.DateTimeField("Обработано", null=True, blank=True)

    class Meta:
        verbose_name = "обращение"
        verbose_name_plural = "обращения"
        db_table = "feedback_messages"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    subject__regex=NONBLANK,
                    sender_name__regex=NONBLANK,
                    email__regex=NONBLANK,
                    message__regex=NONBLANK,
                ),
                name="feedback_fields_filled",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status=FeedbackStatus.NEW,
                        handled_by__isnull=True,
                        handled_at__isnull=True,
                    )
                    | Q(
                        status__in=[
                            FeedbackStatus.HANDLED, FeedbackStatus.ARCHIVED
                        ],
                        handled_by__isnull=False,
                        handled_at__isnull=False,
                    )
                ),
                name="feedback_handling_valid",
            ),
        ]

    def __str__(self):
        return self.subject
