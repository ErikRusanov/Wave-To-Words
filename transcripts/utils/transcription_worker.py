import logging

from django.utils import timezone

from transcripts.models import Transcript

logger = logging.getLogger(__name__)


class TranscriptionWorker:
    """
    Воркер для обработки транскриптов.
    Берет из БД записи в статусе "В очереди" (queued) и обрабатывает их.
    """

    def __init__(self, batch_size=20):
        """
        Инициализация воркера.

        Args:
            batch_size (int): Максимальное количество транскриптов для одновременной обработки
        """
        self.batch_size = batch_size

    def process_transcripts(self):
        """
        Обработка транскриптов, находящихся в очереди.

        Returns:
            int: Количество обработанных транскриптов
        """
        # Получаем до batch_size транскриптов со статусом 'queued'
        queued_transcripts = Transcript.objects.filter(status="queued")[
            : self.batch_size
        ]

        count = queued_transcripts.count()
        if count == 0:
            logger.info("Нет транскриптов в очереди")
            return 0

        logger.info(f"Найдено {count} транскрипт(ов) в очереди")

        # Обрабатываем каждый транскрипт
        for transcript in queued_transcripts:
            transcript_id = transcript.id
            transcript_name = transcript.name

            # Логируем что транскрипт взят в работу
            logger.info(f"Транскрипт {transcript_id} '{transcript_name}' взят в работу")

            # Обновляем статус транскрипта
            transcript.status = "processing"
            transcript.processing_started_at = timezone.now()
            transcript.save()

        logger.info(f"Обработано {count} транскрипт(ов)")
        return count
