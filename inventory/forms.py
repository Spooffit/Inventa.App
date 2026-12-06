from django import forms

from . import models


class EquipmentAttachmentForm(forms.Form):
    file = forms.FileField(
        label="Файл", max_length=255,
        help_text=(
            "JPEG, PNG или PDF без шифрования. До 2 МиБ на файл "
            "и до 24 мегапикселей на изображение."
        ),
        widget=forms.ClearableFileInput(
            attrs={"accept": ".jpg,.jpeg,.png,.pdf"}
        ),
    )


class RelatedIdField(forms.ModelChoiceField):
    """Validate choices and pass their primary keys to services."""

    def clean(self, value):
        instance = super().clean(value)
        return instance.pk if instance is not None else None


def active_locations():
    return models.Location.objects.filter(
        is_active=True, department__is_active=True
    ).select_related("department").order_by("department__name", "name", "pk")


def active_models():
    return models.EquipmentModel.objects.filter(
        is_active=True, category__is_active=True
    ).order_by("manufacturer", "name", "pk")


class EquipmentRegistrationForm(forms.Form):
    inventory_number = forms.CharField(
        label="Инвентарный номер", max_length=40
    )
    name = forms.CharField(label="Название оборудования", max_length=120)
    model_id = RelatedIdField(
        label="Модель", queryset=models.EquipmentModel.objects.none()
    )
    location_id = RelatedIdField(
        label="Место размещения", queryset=models.Location.objects.none()
    )
    condition = forms.ChoiceField(
        label="Состояние", choices=models.EquipmentCondition.choices,
        initial=models.EquipmentCondition.WORKING,
    )
    serial_number = forms.CharField(
        label="Серийный номер", max_length=100,
        required=False, empty_value=None,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["model_id"].queryset = active_models()
        self.fields["location_id"].queryset = active_locations()


class DestinationForm(forms.Form):
    destination_id = RelatedIdField(
        label="Место назначения", queryset=models.Location.objects.none()
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["destination_id"].queryset = active_locations()


class FulfillIssueForm(DestinationForm):
    field_order = ("equipment_id", "destination_id")
    equipment_id = RelatedIdField(
        label="Единица оборудования", queryset=models.Equipment.objects.none()
    )

    def __init__(self, *args, model_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["equipment_id"].queryset = models.Equipment.objects.filter(
            model_id=model_id,
            status=models.EquipmentStatus.STORED,
            condition=models.EquipmentCondition.WORKING,
        ).order_by("inventory_number")


class ReasonForm(forms.Form):
    reason = forms.CharField(
        label="Основание", widget=forms.Textarea(attrs={"rows": 3})
    )


class RequestForm(forms.Form):
    subject = forms.CharField(label="Тема", max_length=120)
    description = forms.CharField(
        label="Подробнее", required=False, empty_value=None,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class IssueRequestForm(RequestForm):
    model_id = RelatedIdField(
        label="Модель", queryset=models.EquipmentModel.objects.none()
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["model_id"].queryset = active_models()


class ReturnRequestForm(RequestForm):
    equipment_id = RelatedIdField(
        label="Оборудование", queryset=models.Equipment.objects.none()
    )

    def __init__(self, *args, employee, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["equipment_id"].queryset = models.Equipment.objects.filter(
            assigned_to=employee, status=models.EquipmentStatus.ISSUED
        ).order_by("inventory_number")


class InventoryForm(forms.Form):
    title = forms.CharField(label="Название ведомости", max_length=120)
    location_id = RelatedIdField(
        label="Место проверки", queryset=models.Location.objects.none()
    )
    note = forms.CharField(
        label="Примечание", required=False, empty_value=None,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location_id"].queryset = active_locations()


class InventoryResultForm(forms.Form):
    result = forms.ChoiceField(
        label="Результат",
        choices=(
            (models.InventoryResult.FOUND, models.InventoryResult.FOUND.label),
            (
                models.InventoryResult.MISSING,
                models.InventoryResult.MISSING.label,
            ),
        ),
    )
    note = forms.CharField(
        label="Примечание", required=False, empty_value=None,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class PublicFeedbackForm(forms.ModelForm):
    message = forms.CharField(
        label="Сообщение", max_length=4000,
        widget=forms.Textarea(attrs={"rows": 6}),
    )

    class Meta:
        model = models.FeedbackMessage
        fields = ("sender_name", "email", "subject", "message")
        labels = {
            "sender_name": "Имя",
            "email": "Электронная почта",
            "subject": "Тема",
        }
        help_texts = {
            "email": "Укажите адрес, на который можно ответить.",
        }
