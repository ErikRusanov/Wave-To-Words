import io
import logging
import os

from django.conf import settings
from django.http import HttpResponse
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from ..models import Transcript

# Настройка логирования
logger = logging.getLogger(__name__)


def add_header_with_logo(doc, logo_path):
    """
    Добавляет логотип и название в начало документа рядом друг с другом
    """
    # Создаем один параграф для логотипа и названия
    header_paragraph = doc.add_paragraph()

    # Добавляем логотип
    logo_run = header_paragraph.add_run()
    logo_run.add_picture(logo_path, width=Inches(1.2))

    # Добавляем пробел для отступа
    header_paragraph.add_run("    ")

    # Добавляем название (в том же параграфе)
    name_run = header_paragraph.add_run("Wave to Words")
    name_run.font.size = Pt(18)
    name_run.font.bold = True
    name_run.font.color.rgb = RGBColor(0, 0, 0)  # Черный цвет

    # Добавляем пустую строку после шапки
    doc.add_paragraph()

    # Добавляем пустую строку после разделителя
    doc.add_paragraph()


def export_to_docx(transcript_id):
    """
    Экспортирует транскрипт в формат .docx

    Args:
        transcript_id: UUID транскрипта

    Returns:
        HttpResponse с прикрепленным .docx файлом
    """
    try:
        # Получаем транскрипт и все связанные данные
        transcript = Transcript.objects.get(id=transcript_id)
        speakers = transcript.speakers.all()

        # Создаем документ
        doc = Document()

        # Путь к логотипу (используем PNG вместо SVG)
        logo_path = os.path.join(
            settings.BASE_DIR, "static", "images", "wave2words.png"
        )

        # Добавляем логотип и название в начало документа
        add_header_with_logo(doc, logo_path)

        # Устанавливаем основной шрифт документа как шрифт без засечек (Arial)
        default_font = doc.styles["Normal"].font
        default_font.name = "Arial"
        default_font.size = Pt(12)

        # Создаем стиль заголовка (тоже без засечек)
        title_style = doc.styles.add_style("TranscriptTitle", WD_STYLE_TYPE.PARAGRAPH)
        title_font = title_style.font
        title_font.name = "Arial"
        title_font.size = Pt(16)
        title_font.bold = True

        # Создаем стиль для имени спикера (тоже без засечек)
        speaker_style = doc.styles.add_style("SpeakerName", WD_STYLE_TYPE.PARAGRAPH)
        speaker_font = speaker_style.font
        speaker_font.name = "Arial"
        speaker_font.size = Pt(12)
        speaker_font.bold = True
        speaker_font.color.rgb = RGBColor(234, 152, 44)  # Оранжевый цвет (#EA982C)

        # Добавляем заголовок с названием транскрипта
        title = doc.add_paragraph(transcript.name, style="TranscriptTitle")
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        # Добавляем информацию о длительности и дате создания
        info_paragraph = doc.add_paragraph()
        info_paragraph.add_run("Дата создания: ").bold = True
        info_paragraph.add_run(f"{transcript.created_at.strftime('%d.%m.%Y')}")

        if transcript.audio_duration_seconds:
            hours = transcript.audio_duration_seconds // 3600
            minutes = (transcript.audio_duration_seconds % 3600) // 60
            seconds = transcript.audio_duration_seconds % 60

            duration_text = ""
            if hours > 0:
                duration_text = f"{hours}ч {minutes}м {seconds}с"
            else:
                duration_text = f"{minutes}м {seconds}с"

            info_paragraph.add_run("\nДлительность: ").bold = True
            info_paragraph.add_run(duration_text)

        doc.add_paragraph()  # Пустая строка для разделения

        # Получаем все сегменты, отсортированные по времени начала
        all_segments = []

        for speaker in speakers:
            segments = speaker.segments.all().order_by("start_seconds")
            for segment in segments:
                all_segments.append({"speaker": speaker, "segment": segment})

        # Сортируем по времени начала
        all_segments.sort(key=lambda x: x["segment"].start_seconds)

        # Добавляем содержимое транскрипта
        current_speaker = None

        for item in all_segments:
            speaker = item["speaker"]
            segment = item["segment"]

            # Форматируем время
            start_minutes = int(segment.start_seconds // 60)
            start_seconds = int(segment.start_seconds % 60)
            start_time = f"{start_minutes:02d}:{start_seconds:02d}"

            # Если сменился спикер, добавляем новый параграф с именем спикера
            if current_speaker != speaker.id:
                speaker_paragraph = doc.add_paragraph(style="SpeakerName")
                speaker_paragraph.add_run(f"{speaker.name} [{start_time}]")
                current_speaker = speaker.id

                # Добавляем текст сегмента
                text_paragraph = doc.add_paragraph()
                text_paragraph.add_run(segment.text)
            else:
                # Если тот же спикер, добавляем текст с отметкой времени
                text_paragraph = doc.add_paragraph()
                text_paragraph.add_run(f"[{start_time}] {segment.text}")

        # Сохраняем документ в буфер
        buffer = io.BytesIO()
        doc.save(buffer)
        buffer.seek(0)

        # Создаем HTTP ответ с файлом
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

        # Формируем имя файла  out of  названия транскрипта
        safe_filename = (
            transcript.name.replace(" ", "_").replace("/", "_").replace("\\", "_")
        )
        response["Content-Disposition"] = f'attachment; filename="{safe_filename}.docx"'

        logger.info(f"Успешно создан .docx документ для транскрипта {transcript_id}")
        return response

    except Transcript.DoesNotExist:
        logger.error(f"Транскрипт с ID {transcript_id} не найден")
        raise
    except Exception as e:
        logger.error(
            f"Ошибка при экспорте транскрипта в .docx: {str(e)}", exc_info=True
        )
        raise
