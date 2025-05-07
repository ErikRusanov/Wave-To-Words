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
