from io import BytesIO
from pathlib import PureWindowsPath
from struct import error as StructError

from django.core.exceptions import ValidationError
from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from .models import ATTACHMENT_MAX_BYTES, AttachmentType, EquipmentAttachment


ALLOWED_EXTENSIONS = {
    ".jpg": AttachmentType.JPEG,
    ".jpeg": AttachmentType.JPEG,
    ".png": AttachmentType.PNG,
    ".pdf": AttachmentType.PDF,
}
IMAGE_FORMATS = {AttachmentType.JPEG: "JPEG", AttachmentType.PNG: "PNG"}
MAX_IMAGE_PIXELS = 24_000_000


def validate_image(content, image_format):
    try:
        with Image.open(BytesIO(content), formats=(image_format,)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValidationError(
                    "Размер изображения превышает 24 мегапикселя."
                )
            image.verify()
        # JPEG decoding also checks pixel data that verify() does not read.
        with Image.open(BytesIO(content), formats=(image_format,)) as image:
            image.load()
    except Image.DecompressionBombError as error:
        raise ValidationError(
            "Размер изображения превышает 24 мегапикселя."
        ) from error
    except (OSError, SyntaxError, StructError, ValueError) as error:
        raise ValidationError(
            "Изображение повреждено или не соответствует расширению файла."
        ) from error


def validate_pdf(content):
    try:
        reader = PdfReader(BytesIO(content), strict=True)
        if reader.is_encrypted:
            raise ValidationError("Загрузите PDF без шифрования.")
        if len(reader.pages) == 0:
            raise ValidationError(
                "PDF должен содержать хотя бы одну страницу."
            )
    except (
        PyPdfError, KeyError, TypeError, ValueError, RecursionError
    ) as error:
        raise ValidationError(
            "PDF повреждён или не соответствует расширению файла."
        ) from error


def save_attachment(*, equipment, uploaded_by, uploaded_file):
    name = PureWindowsPath(uploaded_file.name).name.strip()
    if not name or not name.isprintable():
        raise ValidationError("Введите допустимое имя файла.")
    content_type = ALLOWED_EXTENSIONS.get(PureWindowsPath(name).suffix.lower())
    if content_type is None:
        raise ValidationError("Выберите файл JPEG, PNG или PDF.")
    if uploaded_file.size > ATTACHMENT_MAX_BYTES:
        raise ValidationError("Файл должен быть не больше 2 МиБ.")

    content = uploaded_file.read(ATTACHMENT_MAX_BYTES + 1)
    if not content or len(content) > ATTACHMENT_MAX_BYTES:
        raise ValidationError("Размер файла должен быть от 1 байта до 2 МиБ.")
    if content_type == AttachmentType.PDF:
        validate_pdf(content)
    else:
        validate_image(content, IMAGE_FORMATS[content_type])

    return EquipmentAttachment.objects.create(
        equipment=equipment, original_name=name, content_type=content_type,
        content=content, uploaded_by=uploaded_by,
    )
