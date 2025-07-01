import uuid

from django.conf import settings
from django.db import models


class Transcript(models.Model):
    """
    Модель для хранения информации о загруженных файлах и их транскрипциях
    """

    STATUS_CHOICES = (
        ("uploading", "Загрузка"),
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
    status = models.CharField(
        max_length=255, choices=STATUS_CHOICES, default="uploading"
    )
    processing_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.id})"

    def is_minutes_refunded(self):
        """Проверяет, были ли возвращены минуты за этот транскрипт"""
        return self.minute_transactions.filter(status="refunded").exists()

    class Meta:
        ordering = ["-created_at"]


class MinuteTransaction(models.Model):
    """
    Модель для отслеживания списаний и возвратов минут пользователям
    """

    STATUS_CHOICES = (
        ("deducted", "Списано"),
        ("refunded", "Возвращено"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="minute_transactions",
    )
    transcript = models.ForeignKey(
        "Transcript", on_delete=models.CASCADE, related_name="minute_transactions"
    )
    amount = models.IntegerField(help_text="Количество минут")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="deducted")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.email} - {self.transcript.name} - {self.amount} min ({self.status})"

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
