
import json
import uuid
import os

from pathlib import Path

from django.conf import settings
from django.core import signing
from django.http import JsonResponse, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.clickjacking import xframe_options_sameorigin

from .processor import render_pdf, create_selected_pdf


MAX_FILE_SIZE = 25 * 1024 * 1024
TOKEN_MAX_AGE = 3600

TEMP_DIR = Path(
    os.environ.get(
        "PDF_SELECTOR_TMP_DIR",
        "/tmp/pdf_selector"
    )
)


@xframe_options_sameorigin
def selector_page(request):
    return render(
        request,
        "pdf_selector/selector.html"
    )


def get_token(request, filename):

    return signing.dumps({
        "filename": filename,
        "session": request.session.session_key
    })


def resolve_pdf(request, token):

    try:
        data = signing.loads(
            token,
            max_age=TOKEN_MAX_AGE
        )

        if data.get("session") != request.session.session_key:
            return None

        filename = data.get("filename", "")

        if Path(filename).name != filename:
            return None

        if not filename.endswith(".pdf"):
            return None

        path = TEMP_DIR / filename

        if not path.is_file():
            return None

        return path

    except signing.BadSignature:
        return None


@require_POST
@csrf_protect
def upload_pdf(request):

    uploaded = request.FILES.get("file")

    if not uploaded:
        return JsonResponse(
            {"error": "Selecciona un PDF."},
            status=400
        )

    if uploaded.size == 0 or uploaded.size > MAX_FILE_SIZE:
        return JsonResponse(
            {"error": "Archivo vacío o superior a 25 MB."},
            status=400
        )

    TEMP_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    filename = f"{uuid.uuid4().hex}.pdf"
    path = TEMP_DIR / filename

    try:

        with path.open("xb") as destination:
            for chunk in uploaded.chunks():
                destination.write(chunk)

        content = path.read_bytes()

        # Comprobación básica del formato
        if not content.startswith(b"%PDF-"):
            raise ValueError("El archivo no es un PDF válido.")

        pages = render_pdf(content)

        if not request.session.session_key:
            request.session.create()

        token = get_token(request, filename)

        return JsonResponse({
            "success": True,
            "token": token,
            "filename": uploaded.name,
            "total": len(pages),
            "pages": pages
        })

    except Exception as error:

        path.unlink(missing_ok=True)

        return JsonResponse({
            "error": str(error)
        }, status=400)


@require_POST
@csrf_protect
def export_pdf(request):

    try:

        data = json.loads(request.body)

        token = data.get("token")
        selected = data.get("selected")

        if not isinstance(token, str):
            return JsonResponse(
                {"error": "Token inválido."},
                status=400
            )

        if not isinstance(selected, list):
            return JsonResponse(
                {"error": "Selección inválida."},
                status=400
            )

        if not selected or len(selected) > 100:
            return JsonResponse(
                {"error": "Selección inválida."},
                status=400
            )

        if any(type(n) is not int for n in selected):
            return JsonResponse(
                {"error": "Las páginas deben ser números enteros."},
                status=400
            )

        path = resolve_pdf(request, token)

        if path is None:
            return JsonResponse(
                {"error": "El archivo ha caducado o no existe."},
                status=404
            )

        content = path.read_bytes()

        result = create_selected_pdf(
            content,
            selected
        )

        response = HttpResponse(
            result,
            content_type="application/pdf"
        )

        response["Content-Disposition"] = (
            'attachment; filename="documento_seleccionado.pdf"'
        )

        return response

    except (json.JSONDecodeError, TypeError):
        return JsonResponse(
            {"error": "Solicitud incorrecta."},
            status=400
        )

    except Exception as error:
        return JsonResponse(
            {"error": str(error)},
            status=400
        )
