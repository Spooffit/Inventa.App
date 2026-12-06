from django.contrib import messages
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.shortcuts import redirect, render


def post_data(request):
    return request.POST if request.method == "POST" else None


def service_form(
    request, *, form, title, action, success_url, notice, layout, **kwargs
):
    if form.is_bound and form.is_valid():
        try:
            action(actor=request.user, **kwargs, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error.messages)
        except ObjectDoesNotExist:
            form.add_error(None, "Запись недоступна. Обновите страницу.")
        else:
            messages.success(request, notice)
            return redirect(success_url)
    return render(request, "inventory/form.html", {
        "form": form,
        "title": title,
        "back_url": success_url,
        "layout": layout,
    })
