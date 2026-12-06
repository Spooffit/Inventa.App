from django.urls import path

from . import public_pages


app_name = "public"
urlpatterns = [
    path("", public_pages.home, name="home"),
    *[
        path(f"{page}/", public_pages.article, {"page": page}, name=page)
        for page in public_pages.ARTICLES
    ],
    path("documents/", public_pages.documents, name="documents"),
    path("faq/", public_pages.faq, name="faq"),
    path("feedback/", public_pages.feedback, name="feedback"),
]
