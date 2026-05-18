from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import hashlib

import freetype
import fitz
import uharfbuzz as hb
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
from reportlab.lib.colors import Color, HexColor, black, white
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from app.config import PROJECT_ROOT, settings
from app.schemas import CandidatePayload


PAGE_WIDTH, PAGE_HEIGHT = letter
NAVY = HexColor("#0F2D52")
MIDNIGHT = HexColor("#0B1C33")
ROYAL = HexColor("#163B73")
SLATE = HexColor("#5A6C85")
TEXT = HexColor("#10233D")
PANEL = HexColor("#F6F9FE")
BORDER = HexColor("#C8D6EB")
ACCENT = HexColor("#DAE7F8")
SOFT = HexColor("#EEF4FD")
ALERT = HexColor("#B93A3A")
WATERMARK = Color(21 / 255, 62 / 255, 125 / 255, alpha=0.08)
PHOTO_FILL = HexColor("#EAF0F8")

LOGO_SIZE = 48
MARGIN = 22
CONTENT_X = MARGIN + 14
CONTENT_WIDTH = PAGE_WIDTH - (MARGIN + 14) * 2
RIGHT_PANEL_WIDTH = 150
LEFT_PANEL_WIDTH = CONTENT_WIDTH - RIGHT_PANEL_WIDTH - 16
HINDI_HEADER = "उत्तर प्रदेश अधीनस्थ सेवा चयन आयोग, लखनऊ"

_FONTS_READY = False
_HINDI_FONT_NAME = "Helvetica"
_HAS_HINDI_FONT = False
_UPSSSC_LOGO_PATH = PROJECT_ROOT / "UP.jpeg"
_EXAM_CONTROLLER_SIGNATURE_PATH = PROJECT_ROOT / "sig.jpeg"
_STATIC_APPENDIX_PDF_PATH = PROJECT_ROOT / "static.pdf"
_IMAGE_RESAMPLING = Image.Resampling.LANCZOS
_DEVANAGARI_FONT_CANDIDATES = [
    (Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"), 0),
    (Path("/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.ttf"), 0),
    (Path("/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc"), 0),
    (Path("/System/Library/Fonts/Supplemental/ITFDevanagari.ttc"), 0),
    (Path("/System/Library/Fonts/Supplemental/DevanagariMT.ttc"), 0),
    (PROJECT_ROOT / "assets" / "fonts" / "NotoSansDevanagari-Regular.ttf", 0),
]


def register_fonts() -> tuple[str, bool]:
    global _FONTS_READY, _HINDI_FONT_NAME, _HAS_HINDI_FONT

    if _FONTS_READY:
        return _HINDI_FONT_NAME, _HAS_HINDI_FONT

    for path, font_index in _DEVANAGARI_FONT_CANDIDATES:
        if not path.exists():
            continue

        try:
            if path.suffix.lower() == ".ttc":
                pdfmetrics.registerFont(TTFont("GovHindi", str(path), subfontIndex=font_index))
            else:
                pdfmetrics.registerFont(TTFont("GovHindi", str(path)))
            _HINDI_FONT_NAME = "GovHindi"
            _HAS_HINDI_FONT = True
            break
        except Exception:
            continue

    _FONTS_READY = True
    return _HINDI_FONT_NAME, _HAS_HINDI_FONT


def _resolve_devanagari_font() -> tuple[Path, int] | None:
    for path, font_index in _DEVANAGARI_FONT_CANDIDATES:
        if path.exists():
            return path, font_index
    return None


@lru_cache(maxsize=16)
def _render_shaped_hindi_text(text: str, pixel_size: int, color_rgb: tuple[int, int, int]) -> bytes | None:
    font_spec = _resolve_devanagari_font()
    if font_spec is None:
        return None

    font_path, font_index = font_spec

    face = freetype.Face(str(font_path), index=font_index)
    face.set_pixel_sizes(0, pixel_size)

    font_data = font_path.read_bytes()
    hb_face = hb.Face(font_data, font_index)
    hb_font = hb.Font(hb_face)
    hb.ot_font_set_funcs(hb_font)
    hb_font.scale = (face.size.x_ppem << 6, face.size.y_ppem << 6)

    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(hb_font, buffer)

    entries: list[tuple[float, float, int, int, bytes]] = []
    pen_x = 0.0
    pen_y = 0.0
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    for info, position in zip(buffer.glyph_infos, buffer.glyph_positions):
        face.load_glyph(info.codepoint, freetype.FT_LOAD_RENDER)
        bitmap = face.glyph.bitmap
        x = pen_x + position.x_offset / 64 + face.glyph.bitmap_left
        y = pen_y - position.y_offset / 64 - face.glyph.bitmap_top
        entries.append((x, y, bitmap.width, bitmap.rows, bytes(bitmap.buffer)))

        if bitmap.width and bitmap.rows:
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            max_x = max(max_x, x + bitmap.width)
            max_y = max(max_y, y + bitmap.rows)

        pen_x += position.x_advance / 64
        pen_y += position.y_advance / 64

    if max_x == float("-inf") or max_y == float("-inf"):
        return None

    width = int(max_x - min_x + 10)
    height = int(max_y - min_y + 10)
    image = Image.new("RGBA", (width, height), (255, 255, 255, 0))

    for x, y, glyph_width, glyph_height, glyph_buffer in entries:
        if not glyph_width or not glyph_height:
            continue
        alpha = Image.frombytes("L", (glyph_width, glyph_height), glyph_buffer)
        glyph_image = Image.new("RGBA", (glyph_width, glyph_height), (*color_rgb, 255))
        image.paste(
            glyph_image,
            (int(round(x - min_x + 5)), int(round(y - min_y + 5))),
            alpha,
        )

    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@lru_cache(maxsize=32)
def _optimized_image_bytes(
    path: Path,
    max_width: int,
    max_height: int,
    *,
    quality: int = 70,
    grayscale: bool = False,
) -> bytes:
    with Image.open(path) as source_image:
        image = ImageOps.exif_transpose(source_image)
        if grayscale:
            image = image.convert("L")
        else:
            image = image.convert("RGB")
        image.thumbnail((max_width, max_height), _IMAGE_RESAMPLING)
        output = BytesIO()
        image.save(output, format="JPEG", quality=quality, optimize=True, progressive=True)
        return output.getvalue()


def _draw_logo(pdf: canvas.Canvas, x: float, y: float) -> None:
    if _UPSSSC_LOGO_PATH.exists():
        try:
            image = ImageReader(str(_UPSSSC_LOGO_PATH))
            pdf.drawImage(
                image,
                x - (LOGO_SIZE / 2),
                y - (LOGO_SIZE / 2),
                width=LOGO_SIZE,
                height=LOGO_SIZE,
                preserveAspectRatio=True,
                mask="auto",
            )
            return
        except Exception:
            pass

    pdf.saveState()
    pdf.setStrokeColor(NAVY)
    pdf.setFillColor(white)
    pdf.circle(x, y, LOGO_SIZE / 2, stroke=1, fill=1)
    pdf.circle(x, y, LOGO_SIZE / 2 - 4, stroke=1, fill=0)
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawCentredString(x, y + 2, "UP")
    pdf.setFont("Helvetica", 6)
    pdf.drawCentredString(x, y - 12, "UPSSSC")
    pdf.restoreState()


def _draw_watermark(pdf: canvas.Canvas) -> None:
    if _UPSSSC_LOGO_PATH.exists():
        try:
            image = ImageReader(str(_UPSSSC_LOGO_PATH))
            image_width, image_height = image.getSize()
            max_size = 300
            scale = min(max_size / image_width, max_size / image_height)
            draw_width = image_width * scale
            draw_height = image_height * scale
            draw_x = (PAGE_WIDTH - draw_width) / 2
            draw_y = (PAGE_HEIGHT - draw_height) / 2 - 18

            pdf.saveState()
            if hasattr(pdf, "setFillAlpha"):
                pdf.setFillAlpha(0.08)
            pdf.drawImage(
                image,
                draw_x,
                draw_y,
                width=draw_width,
                height=draw_height,
                preserveAspectRatio=True,
                mask="auto",
            )
            pdf.restoreState()
            return
        except Exception:
            pass

    pdf.saveState()
    pdf.setStrokeColor(WATERMARK)
    pdf.setFillColor(WATERMARK)
    pdf.setLineWidth(2)
    pdf.circle(PAGE_WIDTH / 2, PAGE_HEIGHT / 2 - 8, 150, stroke=1, fill=0)
    pdf.circle(PAGE_WIDTH / 2, PAGE_HEIGHT / 2 - 8, 120, stroke=1, fill=0)
    pdf.setFont("Helvetica-Bold", 60)
    pdf.drawCentredString(PAGE_WIDTH / 2, PAGE_HEIGHT / 2 + 10, "PET")
    pdf.setFont("Helvetica-Bold", 28)
    pdf.drawCentredString(PAGE_WIDTH / 2, PAGE_HEIGHT / 2 - 32, "2025")
    pdf.restoreState()


def _draw_box(
    pdf: canvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    radius: float = 10,
    fill_color=white,
    stroke_color=BORDER,
    line_width: float = 1,
) -> None:
    pdf.saveState()
    pdf.setLineWidth(line_width)
    pdf.setStrokeColor(stroke_color)
    pdf.setFillColor(fill_color)
    pdf.roundRect(x, y, width, height, radius, stroke=1, fill=1)
    pdf.restoreState()


def _draw_section_title(pdf: canvas.Canvas, x: float, y: float, title: str) -> None:
    pdf.saveState()
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(x, y, title.upper())
    pdf.setStrokeColor(ROYAL)
    pdf.setLineWidth(1.2)
    pdf.line(x, y - 5, x + 120, y - 5)
    pdf.restoreState()


def _draw_label_value(
    pdf: canvas.Canvas,
    x: float,
    y: float,
    width: float,
    label: str,
    value: str,
    value_font_size: int = 11,
    row_height: float = 34,
) -> None:
    pdf.saveState()
    pdf.setStrokeColor(BORDER)
    pdf.setFillColor(white)
    pdf.roundRect(x, y - row_height + 2, width, row_height, 8, stroke=1, fill=1)
    pdf.setFillColor(SLATE)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(x + 10, y - 10, label.upper())
    pdf.setFillColor(TEXT)
    pdf.setFont("Helvetica-Bold", value_font_size)

    lines = simpleSplit(value, "Helvetica-Bold", value_font_size, width - 20)
    line_y = y - 24
    for line in lines[:2]:
        pdf.drawString(x + 10, line_y, line)
        line_y -= value_font_size + 2
    pdf.restoreState()


def _draw_wrapped_block(
    pdf: canvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    label: str,
    value: str,
) -> None:
    pdf.saveState()
    pdf.setStrokeColor(BORDER)
    pdf.setFillColor(white)
    pdf.roundRect(x, y - height + 2, width, height, 8, stroke=1, fill=1)
    pdf.setFillColor(SLATE)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(x + 10, y - 10, label.upper())
    pdf.setFillColor(TEXT)
    pdf.setFont("Helvetica-Bold", 11)
    lines = simpleSplit(value, "Helvetica-Bold", 11, width - 20)
    current_y = y - 24
    for line in lines[:3]:
        pdf.drawString(x + 10, current_y, line)
        current_y -= 13
    pdf.restoreState()


def _draw_qr_block(pdf: canvas.Canvas, x: float, y: float, candidate: CandidatePayload) -> None:
    _draw_box(pdf, x, y, RIGHT_PANEL_WIDTH, 108, radius=12, fill_color=white)
    pdf.setFillColor(SLATE)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(x + 12, y + 92, "VERIFICATION QR")

    qr_widget = qr.QrCodeWidget(candidate.roll_number)
    bounds = qr_widget.getBounds()
    qr_width = bounds[2] - bounds[0]
    qr_height = bounds[3] - bounds[1]
    size = 72
    drawing = Drawing(size, size, transform=[size / qr_width, 0, 0, size / qr_height, 0, 0])
    drawing.add(qr_widget)
    renderPDF.draw(drawing, pdf, x + (RIGHT_PANEL_WIDTH - size) / 2, y + 14)


def build_qr_svg(value: str, size: int = 96) -> bytes:
    qr_widget = qr.QrCodeWidget(value)
    bounds = qr_widget.getBounds()
    qr_width = bounds[2] - bounds[0]
    qr_height = bounds[3] - bounds[1]
    drawing = Drawing(size, size, transform=[size / qr_width, 0, 0, size / qr_height, 0, 0])
    drawing.add(qr_widget)
    return renderSVG.drawToString(drawing).encode("utf-8")


@lru_cache(maxsize=128)
def _optimized_image_reader(
    path: Path,
    max_width: int,
    max_height: int,
    *,
    quality: int = 70,
    grayscale: bool = False,
) -> ImageReader:
    with Image.open(path) as source_image:
        image = ImageOps.exif_transpose(source_image)
        if grayscale:
            image = image.convert("L")
        else:
            image = image.convert("RGB")
        image.thumbnail((max_width, max_height), _IMAGE_RESAMPLING)
        output = BytesIO()
        image.save(output, format="JPEG", quality=quality, optimize=True, progressive=True)
        output.seek(0)
        return ImageReader(output)


def resolve_candidate_photo_path(photo_path: str | None) -> Path | None:
    if not photo_path:
        return None

    path = Path(photo_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path

    if path.exists() and path.is_file():
        return path
    return None


def _draw_signature_block(pdf: canvas.Canvas, x: float, y: float, title: str, image_path: Path | None = None) -> None:
    _draw_box(pdf, x, y, RIGHT_PANEL_WIDTH, 104, radius=12, fill_color=white)
    pdf.setFillColor(SLATE)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(x + 12, y + 88, title.upper())
    signature_box_x = x + 14
    signature_box_y = y + 16
    signature_box_width = RIGHT_PANEL_WIDTH - 28
    signature_box_height = 58
    pdf.setFillColor(PHOTO_FILL)
    pdf.roundRect(signature_box_x, signature_box_y, signature_box_width, signature_box_height, 10, stroke=0, fill=1)

    if image_path is not None and image_path.exists():
        try:
            image = _optimized_image_reader(
                image_path,
                int(signature_box_width * 1.2),
                int(signature_box_height * 1.2),
                quality=30,
                grayscale=True,
            )
            image_width, image_height = image.getSize()
            scale = min(signature_box_width / image_width, signature_box_height / image_height)
            draw_width = image_width * scale
            draw_height = image_height * scale
            draw_x = signature_box_x + (signature_box_width - draw_width) / 2
            draw_y = signature_box_y + (signature_box_height - draw_height) / 2
            pdf.drawImage(
                image,
                draw_x,
                draw_y,
                width=draw_width,
                height=draw_height,
                preserveAspectRatio=True,
            )
        except Exception:
            pass

    pdf.setStrokeColor(ROYAL)
    pdf.line(x + 18, y + 30, x + RIGHT_PANEL_WIDTH - 18, y + 30)


def _draw_photo_placeholder(pdf: canvas.Canvas, x: float, y: float, candidate: CandidatePayload) -> None:
    _draw_box(pdf, x, y, RIGHT_PANEL_WIDTH, 165, radius=12, fill_color=white)
    pdf.setFillColor(SLATE)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(x + 12, y + 149, "CANDIDATE PHOTO")
    photo_box_x = x + 14
    photo_box_y = y + 16
    photo_box_width = RIGHT_PANEL_WIDTH - 28
    photo_box_height = 122

    pdf.setFillColor(PHOTO_FILL)
    pdf.roundRect(photo_box_x, photo_box_y, photo_box_width, photo_box_height, 10, stroke=0, fill=1)

    photo_path = resolve_candidate_photo_path(candidate.photo_path)
    if photo_path is not None:
        try:
            image = _optimized_image_reader(
                photo_path,
                int(photo_box_width * 1.2),
                int(photo_box_height * 1.2),
                quality=38,
            )
            image_width, image_height = image.getSize()
            scale = min(photo_box_width / image_width, photo_box_height / image_height)
            draw_width = image_width * scale
            draw_height = image_height * scale
            draw_x = photo_box_x + (photo_box_width - draw_width) / 2
            draw_y = photo_box_y + (photo_box_height - draw_height) / 2
            pdf.drawImage(
                image,
                draw_x,
                draw_y,
                width=draw_width,
                height=draw_height,
                preserveAspectRatio=True,
            )
            pdf.setStrokeColor(BORDER)
            pdf.setLineWidth(1)
            pdf.roundRect(photo_box_x, photo_box_y, photo_box_width, photo_box_height, 10, stroke=1, fill=0)
            return
        except Exception:
            pass

    pdf.setStrokeColor(BORDER)
    pdf.setLineWidth(1)
    pdf.line(x + 24, y + 26, x + RIGHT_PANEL_WIDTH - 24, y + 128)
    pdf.line(x + 24, y + 128, x + RIGHT_PANEL_WIDTH - 24, y + 26)
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", 20)
    initials = "".join(part[0] for part in candidate.name.split()[:2]).upper() or "C"
    pdf.drawCentredString(x + RIGHT_PANEL_WIDTH / 2, y + 78, initials)
    pdf.setFillColor(SLATE)
    pdf.setFont("Helvetica", 8)
    pdf.drawCentredString(x + RIGHT_PANEL_WIDTH / 2, y + 60, "Photo placeholder")


def _draw_signature_placeholder(pdf: canvas.Canvas, x: float, y: float, candidate: CandidatePayload) -> None:
    _draw_signature_block(pdf, x, y, "Candidate's Signature")


def _draw_exam_controller_signature(pdf: canvas.Canvas, x: float, y: float) -> None:
    _draw_signature_block(pdf, x, y, "Examination Controller", _EXAM_CONTROLLER_SIGNATURE_PATH)


def _draw_footer(pdf: canvas.Canvas, generated_at: datetime) -> None:
    footer_y = 34
    pdf.saveState()
    pdf.setStrokeColor(BORDER)
    pdf.line(CONTENT_X, footer_y + 22, CONTENT_X + CONTENT_WIDTH, footer_y + 22)
    pdf.setFillColor(TEXT)
    pdf.setFont("Helvetica", 8)
    pdf.drawString(
        CONTENT_X,
        footer_y + 8,
        f"Admit card downloaded on: {generated_at.strftime('%d/%m/%Y %I:%M:%S %p')}",
    )
    pdf.drawRightString(CONTENT_X + CONTENT_WIDTH, footer_y + 8, settings.website_url)
    pdf.restoreState()


def _build_border_overlay(page_width: float, page_height: float) -> bytes:
    buffer = BytesIO()
    overlay = canvas.Canvas(buffer, pagesize=(page_width, page_height))
    _draw_box(
        overlay,
        MARGIN,
        MARGIN,
        page_width - 2 * MARGIN,
        page_height - 2 * MARGIN,
        radius=18,
        fill_color=Color(1, 1, 1, alpha=0),
        stroke_color=BORDER,
    )
    overlay.save()
    buffer.seek(0)
    return buffer.getvalue()


def _build_download_timestamp_overlay(
    page_width: float,
    page_height: float,
    downloaded_at: datetime,
) -> bytes:
    buffer = BytesIO()
    overlay = canvas.Canvas(buffer, pagesize=(page_width, page_height))
    overlay.setPageCompression(1)
    overlay.saveState()
    overlay.setFillColor(white)
    overlay.rect(CONTENT_X - 2, 38, 250, 12, stroke=0, fill=1)
    overlay.setFillColor(TEXT)
    overlay.setFont("Helvetica", 8)
    overlay.drawString(
        CONTENT_X,
        42,
        f"Admit card downloaded on: {downloaded_at.strftime('%d/%m/%Y %I:%M:%S %p')}",
    )
    overlay.restoreState()
    overlay.save()
    buffer.seek(0)
    return buffer.getvalue()


def stamp_download_timestamp(pdf_bytes: bytes, downloaded_at: datetime) -> bytes:
    try:
        writer = PdfWriter()
        reader = PdfReader(BytesIO(pdf_bytes))

        for index, page in enumerate(reader.pages):
            if index == 0:
                overlay_reader = PdfReader(
                    BytesIO(
                        _build_download_timestamp_overlay(
                            float(page.mediabox.width),
                            float(page.mediabox.height),
                            downloaded_at,
                        )
                    )
                )
                page.merge_page(overlay_reader.pages[0])
            writer.add_page(page)

        output = BytesIO()
        writer.write(output)
        return output.getvalue()
    except Exception:
        return pdf_bytes


def _append_static_pages(pdf_bytes: bytes) -> bytes:
    if not _STATIC_APPENDIX_PDF_PATH.exists():
        return pdf_bytes

    try:
        writer = PdfWriter()
        primary_reader = PdfReader(BytesIO(pdf_bytes))
        appendix_reader = PdfReader(BytesIO(_get_rasterized_static_appendix_bytes()))

        for page in primary_reader.pages:
            writer.add_page(page)
        for page in appendix_reader.pages:
            writer.add_page(page)

        output = BytesIO()
        writer.write(output)
        return output.getvalue()
    except Exception:
        return pdf_bytes


@lru_cache(maxsize=1)
def _get_rasterized_static_appendix_bytes() -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    pdf.setPageCompression(1)

    with fitz.open(str(_STATIC_APPENDIX_PDF_PATH)) as appendix_document:
        for appendix_page in appendix_document:
            pixmap = appendix_page.get_pixmap(dpi=90, alpha=False)
            image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
            image_buffer = BytesIO()
            image.save(image_buffer, format="JPEG", quality=30, optimize=True, progressive=True)
            image_buffer.seek(0)
            image_reader = ImageReader(image_buffer)
            image_width, image_height = image_reader.getSize()

            max_width = PAGE_WIDTH - (2 * MARGIN) - 12
            max_height = PAGE_HEIGHT - (2 * MARGIN) - 12
            scale = min(max_width / image_width, max_height / image_height)
            draw_width = image_width * scale
            draw_height = image_height * scale
            draw_x = (PAGE_WIDTH - draw_width) / 2
            draw_y = (PAGE_HEIGHT - draw_height) / 2

            pdf.setFillColor(white)
            pdf.rect(0, 0, PAGE_WIDTH, PAGE_HEIGHT, stroke=0, fill=1)
            _draw_box(pdf, MARGIN, MARGIN, PAGE_WIDTH - 2 * MARGIN, PAGE_HEIGHT - 2 * MARGIN, radius=18)
            pdf.drawImage(
                image_reader,
                draw_x,
                draw_y,
                width=draw_width,
                height=draw_height,
                preserveAspectRatio=True,
            )
            pdf.showPage()

    pdf.save()
    return output.getvalue()


@lru_cache(maxsize=1)
def get_static_appendix_page_count() -> int:
    if not _STATIC_APPENDIX_PDF_PATH.exists():
        return 0
    with fitz.open(str(_STATIC_APPENDIX_PDF_PATH)) as appendix_document:
        return appendix_document.page_count


@lru_cache(maxsize=8)
def get_static_appendix_page_image(page_number: int) -> bytes:
    if not _STATIC_APPENDIX_PDF_PATH.exists():
        raise FileNotFoundError("static appendix PDF not found")

    with fitz.open(str(_STATIC_APPENDIX_PDF_PATH)) as appendix_document:
        if page_number < 1 or page_number > appendix_document.page_count:
            raise IndexError("appendix page out of range")
        appendix_page = appendix_document.load_page(page_number - 1)
        pixmap = appendix_page.get_pixmap(dpi=144, alpha=False)
        image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()


def build_secure_dob_token(roll_number: str, date_of_birth: str) -> str:
    digest = hashlib.sha256(
        f"{settings.admit_card_filename_secret}|{roll_number}|{date_of_birth}".encode("utf-8")
    ).hexdigest()
    return digest[:16]


def build_secure_admit_card_filename(roll_number: str, date_of_birth: str) -> str:
    return f"admit_card_{roll_number}_{build_secure_dob_token(roll_number, date_of_birth)}.pdf"


def build_legacy_pregenerated_pdf_path(roll_number: str) -> Path:
    return Path(settings.pregenerated_pdf_dir) / f"admit_card_{roll_number}.pdf"




def build_admit_card_pdf(candidate: CandidatePayload, generated_at: datetime, requested_from: str) -> bytes:
    hindi_font_name, has_hindi_font = register_fonts()
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.setPageCompression(1)
    pdf.setTitle(f"Admit Card - {candidate.roll_number}")
    pdf.setAuthor("PET Admit Card Portal")
    pdf.setSubject(f"Admit card generated for {candidate.name}")
    pdf.setCreator(f"FastAPI Admit Card Service | {requested_from}")

    pdf.setFillColor(white)
    pdf.rect(0, 0, PAGE_WIDTH, PAGE_HEIGHT, stroke=0, fill=1)
    _draw_box(pdf, MARGIN, MARGIN, PAGE_WIDTH - 2 * MARGIN, PAGE_HEIGHT - 2 * MARGIN, radius=18)
    _draw_watermark(pdf)

    header_y = PAGE_HEIGHT - 92
    logo_center_x = CONTENT_X + 24
    header_text_center_x = PAGE_WIDTH / 2 + 26
    _draw_logo(pdf, logo_center_x, header_y + 20)

    pdf.setFillColor(ALERT)
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawCentredString(
        header_text_center_x,
        header_y + 34,
        "Uttar Pradesh Subordinate Services Selection Commission, Lucknow",
    )

    pdf.setFillColor(TEXT)
    hindi_header_image = _render_shaped_hindi_text(HINDI_HEADER, 20, (16, 35, 61))
    if hindi_header_image:
        hindi_image = ImageReader(BytesIO(hindi_header_image))
        image_width, image_height = hindi_image.getSize()
        target_width = min(image_width, 370)
        scale = target_width / image_width
        target_height = image_height * scale
        pdf.drawImage(
            hindi_image,
            header_text_center_x - (target_width / 2),
            header_y + 18 - (target_height / 2),
            width=target_width,
            height=target_height,
            mask="auto",
        )
    else:
        pdf.setFont(hindi_font_name, 10 if has_hindi_font else 8)
        pdf.drawCentredString(
            header_text_center_x,
            header_y + 18,
            HINDI_HEADER if has_hindi_font else "Uttar Pradesh Adhinasth Seva Chayan Aayog, Lucknow",
        )

    pdf.setFillColor(ROYAL)
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawCentredString(header_text_center_x, header_y - 8, settings.exam_name)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawCentredString(header_text_center_x, header_y - 24, f"ADVERTISEMENT NO. {settings.advertisement_number}")

    roll_banner_y = PAGE_HEIGHT - 154
    pdf.setFillColor(NAVY)
    pdf.roundRect(CONTENT_X, roll_banner_y, 195, 34, 10, stroke=0, fill=1)
    pdf.setFillColor(white)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(CONTENT_X + 12, roll_banner_y + 11, "ROLL NUMBER")
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(CONTENT_X + 96, roll_banner_y + 9, candidate.roll_number)

    panel_x = CONTENT_X
    right_x = CONTENT_X + LEFT_PANEL_WIDTH + 16

    _draw_qr_block(pdf, right_x, PAGE_HEIGHT - 236, candidate)
    _draw_photo_placeholder(pdf, right_x, PAGE_HEIGHT - 414, candidate)
    _draw_signature_placeholder(pdf, right_x, PAGE_HEIGHT - 530, candidate)
    _draw_exam_controller_signature(pdf, right_x, PAGE_HEIGHT - 646)

    details_title_y = PAGE_HEIGHT - 202
    _draw_section_title(pdf, panel_x, details_title_y, "Candidate Details")
    row_top = details_title_y - 18
    row_gap = 40
    column_gap = 12
    half_width = (LEFT_PANEL_WIDTH - column_gap) / 2

    _draw_label_value(pdf, panel_x, row_top, half_width, "Registration Number", candidate.registration_number)
    _draw_label_value(pdf, panel_x + half_width + column_gap, row_top, half_width, "Candidate Name", candidate.name)

    _draw_label_value(
        pdf,
        panel_x,
        row_top - row_gap,
        half_width,
        "Date of Birth / Gender",
        f"{candidate.date_of_birth.strftime('%d/%m/%Y')} / {candidate.gender}",
        value_font_size=10,
    )
    _draw_label_value(
        pdf,
        panel_x + half_width + column_gap,
        row_top - row_gap,
        half_width,
        "Father's Name",
        candidate.father_name,
    )

    _draw_label_value(pdf, panel_x, row_top - row_gap * 2, half_width, "Category", candidate.category)
    _draw_label_value(
        pdf,
        panel_x + half_width + column_gap,
        row_top - row_gap * 2,
        half_width,
        "Native of U.P.",
        candidate.native_of_up,
        value_font_size=10,
    )

    centre_title_y = PAGE_HEIGHT - 354
    _draw_section_title(pdf, panel_x, centre_title_y, "Examination Centre Details")
    centre_top = centre_title_y - 18
    _draw_label_value(pdf, panel_x, centre_top, half_width, "Center Code", candidate.center_code)
    _draw_label_value(pdf, panel_x + half_width + column_gap, centre_top, half_width, "District Name", candidate.district_name)
    _draw_wrapped_block(pdf, panel_x, centre_top - row_gap, LEFT_PANEL_WIDTH, 46, "Centre Name", candidate.centre_name)
    _draw_wrapped_block(
        pdf,
        panel_x,
        centre_top - row_gap - 52,
        LEFT_PANEL_WIDTH,
        58,
        "Centre Address",
        candidate.centre_address,
    )

    schedule_title_y = PAGE_HEIGHT - 540
    _draw_section_title(pdf, panel_x, schedule_title_y, "Examination Schedule")
    schedule_top = schedule_title_y - 18
    _draw_label_value(pdf, panel_x, schedule_top, half_width, "Exam Date", candidate.exam_date.strftime("%d %B %Y"), value_font_size=10)
    _draw_label_value(pdf, panel_x + half_width + column_gap, schedule_top, half_width, "Exam Timing", candidate.exam_time, value_font_size=10)
    _draw_label_value(pdf, panel_x, schedule_top - row_gap, half_width, "Reporting Time", candidate.reporting_time)
    _draw_label_value(
        pdf,
        panel_x + half_width + column_gap,
        schedule_top - row_gap,
        half_width,
        "Entry Closing Time",
        candidate.entry_closing_time,
    )

    instruction_y = 68
    instruction_height = 72
    _draw_box(pdf, panel_x, instruction_y, LEFT_PANEL_WIDTH, instruction_height, radius=12, fill_color=SOFT)
    pdf.setFillColor(NAVY)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(panel_x + 12, instruction_y + instruction_height - 18, "Candidate Instructions")
    note_y = instruction_y + instruction_height - 34
    pdf.setFillColor(ALERT)
    pdf.setFont("Helvetica-Bold", 8.5)
    pdf.drawString(panel_x + 12, note_y, "Note:")
    pdf.setFillColor(TEXT)
    pdf.setFont("Helvetica", 8.5)
    pdf.drawString(
        panel_x + 40,
        note_y,
        "Candidate must carefully read the Admit Card instructions provided below.",
    )

    _draw_footer(pdf, generated_at)

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return _append_static_pages(buffer.getvalue())


def build_pregenerated_pdf_path(roll_number: str, date_of_birth: str) -> Path:
    return Path(settings.pregenerated_pdf_dir) / build_secure_admit_card_filename(roll_number, date_of_birth)
