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