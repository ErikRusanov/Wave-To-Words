import uuid

from django.conf import settings
from django.db import models


class Transcript(models.Model):
    """
    Модель для хранения информации о загруженных файлах и их транскрипциях
    """

    STATUS_CHOICES = (
        ("queued", "В очереди"),
        ("processing", "Обработка"),
        ("completed", "Завершено"),
        ("waiting_for_transcription", "Не запущено"),
        ("error", "Ошибка"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transcripts"
    )
    name = models.CharField(max_length=255, default="Unnamed Recording")
    s3_key = models.CharField(max_length=255)
    file_size_bytes = models.BigIntegerField()
    audio_duration_seconds = models.IntegerField()
    status = models.CharField(max_length=255, choices=STATUS_CHOICES, default="queued")
    processing_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    minutes_refunded = models.BooleanField(
        default=False, help_text="Были ли возвращены минуты за этот транскрипт"
    )

    def __str__(self):
        return f"{self.name} ({self.id})"

    class Meta:
        ordering = ["-created_at"]


class Speaker(models.Model):
    """Model for storing speaker information in a transcript."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transcript = models.ForeignKey(
        Transcript, on_delete=models.CASCADE, related_name="speakers"
    )
    name = models.CharField(max_length=255)

    def __str__(self):
        return self.name


class TranscriptSegment(models.Model):
    """Model for storing transcript segment information."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    speaker = models.ForeignKey(
        Speaker, on_delete=models.CASCADE, related_name="segments"
    )
    start_seconds = models.FloatField()
    end_seconds = models.FloatField()
    text = models.TextField()

    class Meta:
        ordering = ["start_seconds"]

    def __str__(self):
        return f"{self.speaker.name}: {self.text[:50]}..."
