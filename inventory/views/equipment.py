from io import BytesIO

from django.http import FileResponse
from django.shortcuts import get_object_or_404, render

from inventory import models


def assigned_equipment(user):
    return models.Equipment.objects.filter(
        assigned_to=user, status=models.EquipmentStatus.ISSUED,
    )


def render_equipment_card(
    request, entry, *, layout, back_route, download_route, form=None
):
    files = entry.equipmentattachment_set.defer("content").order_by(
        "-uploaded_at", "-pk"
    )
    return render(request, "inventory/equipment_detail.html", {
        "title": f"{entry.inventory_number} · {entry.name}",
        "layout": layout,
        "entry": entry,
        "files": files,
        "back_route": back_route,
        "download_route": download_route,
        "form": form,
    })


def download_equipment_attachment(equipment, pk, attachment_pk):
    attachment = get_object_or_404(
        models.EquipmentAttachment, equipment__in=equipment,
        equipment_id=pk, pk=attachment_pk,
    )
    return FileResponse(
        BytesIO(attachment.content), content_type=attachment.content_type,
        as_attachment=True, filename=attachment.original_name,
    )
