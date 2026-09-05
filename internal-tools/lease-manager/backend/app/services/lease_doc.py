import io

from docxtpl import DocxTemplate

from app.config import settings


def render_lease_draft(context: dict) -> bytes:
    """Merges context data into the .docx lease template and returns the rendered file bytes.

    The template at settings.lease_template_path should contain Jinja2-style
    placeholders matching the context keys, e.g. {{ property_address }},
    {{ tenant_names }}, {{ rent }}, {{ lease_start }}, {{ lease_end }}.
    """
    doc = DocxTemplate(settings.lease_template_path)
    doc.render(context)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
