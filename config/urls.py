from django.urls import path

from inventory.admin import site


urlpatterns = [
    path("admin/", site.urls),
]
