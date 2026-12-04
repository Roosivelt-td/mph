
from django.urls import path

from . import views

app_name = "pdf_selector"

urlpatterns = [
    path(
        "",
        views.selector_page,
        name="index"
    ),

    path(
        "upload/",
        views.upload_pdf,
        name="upload"
    ),

    path(
        "export/",
        views.export_pdf,
        name="export"
    ),
]
