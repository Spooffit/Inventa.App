from django.urls import path

from .views import employee, specialist


app_name = "inventory"
urlpatterns = [
    path("staff/equipment/", specialist.equipment, name="staff-equipment"),
    path(
        "staff/equipment/register/", specialist.register, name="staff-register"
    ),
    path(
        "staff/equipment/<int:pk>/", specialist.equipment_detail,
        name="staff-equipment-detail",
    ),
    path(
        "staff/equipment/<int:pk>/attachments/<int:attachment_pk>/",
        specialist.equipment_attachment, name="staff-equipment-attachment",
    ),
    path("staff/equipment/<int:pk>/move/", specialist.move, name="staff-move"),
    path(
        "staff/equipment/<int:pk>/retire/", specialist.retire,
        name="staff-retire",
    ),
    path("staff/journal/", specialist.journal, name="staff-journal"),
    path("staff/journal/<int:pk>/act/", specialist.act, name="staff-act"),
    path(
        "staff/journal/<int:pk>/act/download/", specialist.download_act,
        name="staff-act-download",
    ),
    path("staff/requests/", specialist.requests, name="staff-requests"),
    path(
        "staff/requests/<int:pk>/fulfill/", specialist.fulfill,
        name="staff-fulfill",
    ),
    path(
        "staff/requests/<int:pk>/reject/", specialist.reject,
        name="staff-reject",
    ),
    path(
        "staff/inventories/", specialist.inventories, name="staff-inventories"
    ),
    path(
        "staff/inventories/open/", specialist.open_inventory,
        name="staff-open-inventory",
    ),
    path(
        "staff/inventories/<int:pk>/", specialist.inventory,
        name="staff-inventory",
    ),
    path(
        "staff/inventories/<int:pk>/download/", specialist.download_inventory,
        name="staff-inventory-download",
    ),
    path(
        "staff/inventories/<int:pk>/items/<int:item_pk>/",
        specialist.record_item, name="staff-record-item",
    ),
    path(
        "staff/inventories/<int:pk>/close/", specialist.close_inventory,
        name="staff-close-inventory",
    ),
    path("employee/equipment/", employee.equipment, name="employee-equipment"),
    path(
        "employee/equipment/<int:pk>/", employee.equipment_detail,
        name="employee-equipment-detail",
    ),
    path(
        "employee/equipment/<int:pk>/attachments/<int:attachment_pk>/",
        employee.equipment_attachment, name="employee-equipment-attachment",
    ),
    path("employee/requests/", employee.requests, name="employee-requests"),
    path(
        "employee/requests/new/", employee.new_request,
        name="employee-new-request",
    ),
    path(
        "employee/requests/issue/", employee.issue_request,
        name="employee-issue-request",
    ),
    path(
        "employee/requests/return/", employee.return_request,
        name="employee-return-request",
    ),
    path("employee/history/", employee.history, name="employee-history"),
    path("employee/acts/", employee.acts, name="employee-acts"),
    path("employee/acts/<int:pk>/", employee.act, name="employee-act"),
    path(
        "employee/acts/<int:pk>/download/", employee.download_act,
        name="employee-act-download",
    ),
]
