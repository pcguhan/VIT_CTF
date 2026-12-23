"""
Timezone utility functions for the platform.
Handles timezone conversion and display formatting.
"""

import pytz
from models.settings import Settings


def get_platform_timezone():
    """Get the configured platform timezone, defaults to UTC."""
    tz_name = Settings.get('timezone', 'UTC')
    try:
        return pytz.timezone(tz_name)
    except pytz.UnknownTimeZoneError:
        return pytz.UTC


def convert_to_platform_tz(dt):
    """
    Convert a datetime to the platform's timezone.
    
    Args:
        dt: A datetime object (naive or aware)
    
    Returns:
        Timezone-aware datetime in platform timezone
    """
    tz = get_platform_timezone()
    
    if dt is None:
        return None
    
    # If naive datetime, assume it's UTC
    if dt.tzinfo is None:
        dt = pytz.UTC.localize(dt)
    
    return dt.astimezone(tz)


def format_datetime(dt, format_str='%Y-%m-%d %H:%M:%S'):
    """
    Format a datetime in the platform's timezone.
    
    Args:
        dt: A datetime object (naive or aware)
        format_str: strftime format string
    
    Returns:
        Formatted datetime string
    """
    if dt is None:
        return 'Never'
    
    tz_dt = convert_to_platform_tz(dt)
    return tz_dt.strftime(format_str)
