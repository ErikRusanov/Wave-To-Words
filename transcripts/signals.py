import logging

from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .models import Transcript
from .utils.storage import delete_file_from_s3, delete_multiple_files_from_s3

# Настройка логирования
logger = logging.getLogger(__name__)


@receiver(pre_delete, sender=Transcript)
def delete_transcript_file_from_s3(sender, instance, **kwargs):
    """
    Сигнал для удаления файла из S3 при удалении записи транскрипта
    """
    if instance.s3_key:
        logger.info(
            f"Инициировано удаление файла из S3 с ключом: {instance.s3_key} для транскрипта: {instance.id}"
        )
        success = delete_file_from_s3(instance.s3_key)
        if success:
            logger.info(f"Файл с ключом {instance.s3_key} успешно удален из S3")
        else:
            logger.warning(f"Не удалось удалить файл с ключом {instance.s3_key} из S3")
    else:
        logger.warning(f"Транскрипт {instance.id} не имеет ключа S3 для удаления")


def delete_s3_files_for_transcripts(transcript_ids):
    """
    Функция для пакетного удаления файлов из S3 по идентификаторам транскриптов

    Args:
        transcript_ids: Список ID транскриптов, файлы которых нужно удалить

    Returns:
        tuple: (success, errors) - Успешность удаления и список ошибок
    """
    if not transcript_ids:
        logger.warning("Пустой список ID транскриптов для удаления файлов")
        return True, []

    try:
        # Получаем все S3 ключи для указанных транскриптов
        transcripts = Transcript.objects.filter(id__in=transcript_ids)
        s3_keys = [t.s3_key for t in transcripts if t.s3_key]

        if not s3_keys:
            logger.warning("Не найдено S3 ключей для удаления файлов")
            return True, []

        logger.info(
            f"Начало пакетного удаления {len(s3_keys)} файлов из S3 для {len(transcript_ids)} транскриптов"
        )
        success, errors = delete_multiple_files_from_s3(s3_keys)

        if success:
            logger.info(f"Все файлы для транскриптов успешно удалены из S3")
        else:
            logger.warning(
                f"Возникли ошибки при удалении некоторых файлов из S3: {errors}"
            )

        return success, errors

    except Exception as e:
        error_msg = f"Ошибка при пакетном удалении файлов из S3: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return False, [{"Message": error_msg}]
