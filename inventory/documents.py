import re
from datetime import datetime
from io import BytesIO
from pathlib import Path

from django.http import FileResponse
from django.utils import timezone
from docxtpl import DocxTemplate
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import models


ACT_FILENAMES = {
    models.OperationKind.ISSUE: "Акт-выдачи",
    models.OperationKind.RETURN: "Акт-возврата",
}
ACT_KINDS = tuple(ACT_FILENAMES)
ACT_TEMPLATE = (
    Path(__file__).with_name("document_templates") / "transfer_act.docx"
)
DOCX_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
XLSX_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)
XML_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
CELL_FONT = Font(name="Arial", size=10, color="17283E")
CELL_ALIGNMENT = Alignment(vertical="center", wrap_text=True)
DATE_FORMAT = "dd.mm.yyyy hh:mm"


def _text(value):
    # XML-based Office files cannot store these control characters.
    return XML_CONTROL_CHARS.sub("", str(value))


def _person(user):
    if user is None:
        return "—"
    return user.get_full_name() or user.get_username()


def _download(buffer, filename, content_type):
    buffer.seek(0)
    return FileResponse(
        buffer, as_attachment=True, filename=filename,
        content_type=content_type,
    )


def transfer_act_download(operation):
    equipment = operation.equipment
    context = {
        "act_number": operation.pk,
        "operation": operation.get_kind_display(),
        "performed_at": timezone.localtime(operation.performed_at).strftime(
            "%d.%m.%Y %H:%M"
        ),
        "inventory_number": equipment.inventory_number,
        "equipment_name": equipment.name,
        "serial_number": equipment.serial_number or "—",
        "from_location": operation.from_location,
        "to_location": operation.to_location,
        "from_assignee": _person(operation.from_assignee),
        "to_assignee": _person(operation.to_assignee),
        "performed_by": _person(operation.performed_by),
    }
    template = DocxTemplate(str(ACT_TEMPLATE))
    template.render(
        {field: _text(value) for field, value in context.items()},
        autoescape=True,
    )
    buffer = BytesIO()
    template.save(buffer)
    filename = f"{ACT_FILENAMES[operation.kind]}-{operation.pk}.docx"
    return _download(buffer, filename, DOCX_TYPE)


def _write_row(sheet, row_number, values):
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row=row_number, column=column)
        cell.font = CELL_FONT
        cell.alignment = CELL_ALIGNMENT
        if isinstance(value, str):
            cell.value = _text(value)
            # Preserve text entries, even if they start with "=".
            cell.data_type = "s"
        elif isinstance(value, datetime):
            cell.value = timezone.make_naive(value)
            cell.number_format = DATE_FORMAT
        else:
            cell.value = value


def inventory_download(inventory):
    items = list(
        inventory.inventoryitem_set.select_related("checked_by").order_by(
            "inventory_number_at_open", "pk"
        )
    )
    found = sum(item.result == models.InventoryResult.FOUND for item in items)
    missing = sum(
        item.result == models.InventoryResult.MISSING for item in items
    )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Ведомость"
    _write_row(sheet, 1, (f"Инвентаризационная ведомость № {inventory.pk}",))
    sheet.merge_cells("A1:F1")
    sheet["A1"].font = Font(name="Arial", size=14, bold=True, color="17283E")
    sheet.row_dimensions[1].height = 23

    _write_row(sheet, 2, ("Название", inventory.title))
    _write_row(sheet, 3, ("Место размещения", inventory.location.name))
    _write_row(sheet, 4, (
        "Открыл", _person(inventory.opened_by), "Дата", inventory.opened_at,
    ))
    _write_row(sheet, 5, (
        "Закрыл", _person(inventory.closed_by), "Дата", inventory.closed_at,
    ))
    _write_row(sheet, 6, ("Примечание", inventory.note or "—"))
    for row_number in (2, 3, 6):
        sheet.merge_cells(
            start_row=row_number, start_column=2,
            end_row=row_number, end_column=6,
        )

    _write_row(sheet, 8, (
        "Ожидалось", len(items), "В наличии", found, "Не найдено", missing,
    ))
    for column, cell in enumerate(sheet[8], start=1):
        cell.font = Font(name="Arial", size=10, bold=True, color="17283E")
        cell.fill = PatternFill("solid", fgColor="EAF0F7")
        if column % 2 == 0:
            cell.alignment = Alignment(horizontal="center", vertical="center")

    _write_row(sheet, 10, (
        "Инвентарный номер", "Оборудование", "Результат",
        "Примечание", "Проверил", "Дата проверки",
    ))
    for cell in sheet[10]:
        cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="132945")
    sheet.row_dimensions[10].height = 22

    for row_number, item in enumerate(items, start=11):
        _write_row(sheet, row_number, (
            item.inventory_number_at_open,
            item.equipment_name_at_open,
            item.get_result_display(),
            item.note or "—",
            _person(item.checked_by),
            item.checked_at,
        ))

    for index, width in enumerate((22, 38, 18, 30, 25, 21), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A11"
    sheet.auto_filter.ref = f"A10:F{sheet.max_row}"
    sheet.sheet_view.showGridLines = False
    sheet.print_title_rows = "1:10"
    sheet.print_area = f"A1:F{sheet.max_row}"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0

    buffer = BytesIO()
    workbook.save(buffer)
    return _download(buffer, f"Ведомость-{inventory.pk}.xlsx", XLSX_TYPE)
