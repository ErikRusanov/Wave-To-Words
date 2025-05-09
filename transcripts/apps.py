from django.apps import AppConfig


class TranscriptsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "transcripts"

    def ready(self):
        # Импорт сигналов для их активации при запуске приложения
        import transcripts.signals  # noqa
