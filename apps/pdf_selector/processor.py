
import base64
import fitz


MAX_PAGES = 100
MAX_RENDER_PIXELS = 20_000_000


def render_pdf(content):

    pdf = fitz.open(
        stream=content,
        filetype="pdf"
    )

    try:
        if pdf.is_encrypted:
            raise ValueError("El PDF está protegido.")

        total = len(pdf)

        if total == 0:
            raise ValueError("El PDF no contiene páginas.")

        if total > MAX_PAGES:
            raise ValueError(
                f"Máximo permitido: {MAX_PAGES} páginas."
            )

        pages = []

        for index, page in enumerate(pdf):

            rect = page.rect

            scale = min(
                1.2,
                (
                    MAX_RENDER_PIXELS /
                    max(rect.width * rect.height, 1)
                ) ** 0.5
            )

            pix = page.get_pixmap(
                matrix=fitz.Matrix(scale, scale),
                alpha=False
            )

            pages.append({
                "number": index + 1,
                "image": base64.b64encode(
                    pix.tobytes("png")
                ).decode("ascii")
            })

        return pages

    finally:
        pdf.close()


def create_selected_pdf(content, selected_pages):

    original = fitz.open(
        stream=content,
        filetype="pdf"
    )

    try:
        total = len(original)

        if not selected_pages:
            raise ValueError("Selecciona al menos una página.")

        if len(selected_pages) > MAX_PAGES:
            raise ValueError("Demasiadas páginas seleccionadas.")

        if len(set(selected_pages)) != len(selected_pages):
            raise ValueError("Existen páginas duplicadas.")

        if any(
            type(n) is not int or n < 0 or n >= total
            for n in selected_pages
        ):
            raise ValueError("Selección de páginas inválida.")

        result = fitz.open()

        try:
            for index in selected_pages:
                result.insert_pdf(
                    original,
                    from_page=index,
                    to_page=index
                )

            return result.tobytes(
                garbage=3,
                deflate=True
            )

        finally:
            result.close()

    finally:
        original.close()
