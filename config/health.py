from django.db import OperationalError, connection
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@require_safe
@never_cache
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except OperationalError:
        return HttpResponse(
            "Database unavailable", status=503, content_type="text/plain"
        )
    return HttpResponse("OK", content_type="text/plain")
