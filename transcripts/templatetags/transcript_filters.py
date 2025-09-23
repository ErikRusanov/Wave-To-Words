from django import template

register = template.Library()


@register.filter
def duration_format(seconds):
    """
    Format duration in seconds to a human-readable format (HH:MM:SS)
    """
    if seconds is None:
        return "00:00"

    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    seconds = seconds % 60

    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    else:
        return f"{minutes:02d}:{seconds:02d}"


@register.filter
def get_item(dictionary, key):
    """
    Allows accessing dictionary items using a key in Django templates
    Usage: {{ my_dict|get_item:some_key }}
    """
    if dictionary is None:
        return None

    return dictionary.get(key)


@register.filter
def format_timestamp(timestamp):
    """
    Format a timestamp (like '01:23') to add hours if needed
    or return the timestamp as is
    """
    if not timestamp:
        return "00:00"

    # If already in proper format, return it
    if timestamp.count(":") >= 1:
        return timestamp

    # Try to convert to int and format
    try:
        seconds = int(float(timestamp))
        minutes = seconds // 60
        remaining_seconds = seconds % 60

        if minutes >= 60:
            hours = minutes // 60
            minutes = minutes % 60
            return f"{hours:02d}:{minutes:02d}:{remaining_seconds:02d}"
        else:
            return f"{minutes:02d}:{remaining_seconds:02d}"
    except (ValueError, TypeError):
        # If conversion fails, return as is
        return timestamp


@register.filter
def format_duration(seconds):
    """
    Форматирует длительность в секундах в читаемый формат
    """
    if not seconds:
        return "0:00"

    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    seconds = seconds % 60

    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    else:
        return f"{minutes}:{seconds:02d}"
