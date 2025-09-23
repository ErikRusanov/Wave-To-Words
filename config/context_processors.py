from django.conf import settings


def settings_context(request):
    """
    Makes selected Django settings available to all templates.
    """
    return {
        "settings": {
            "TELEGRAM_SUPPORT_URL": settings.TELEGRAM_SUPPORT_URL,
        }
    }
