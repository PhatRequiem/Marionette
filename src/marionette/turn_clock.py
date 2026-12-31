"""One local, timezone-aware clock sample for a model turn."""
from datetime import datetime, timezone
from functools import lru_cache
import re
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones


# Examples span the date line. Cities sharing a country may have different dates.
WORLD = ('Pacific/Kiritimati', 'Pacific/Auckland', 'Australia/Sydney', 'Asia/Tokyo',
         'Asia/Shanghai', 'Asia/Bangkok', 'Asia/Kolkata', 'Africa/Nairobi',
         'Europe/Paris', 'Europe/London', 'America/New_York', 'America/Los_Angeles',
         'Pacific/Honolulu', 'Pacific/Pago_Pago')
WORLD_QUERY = re.compile(
    r"\b(?:new year|time\s*zones?|world clock|midnight|"
    r"(?:in|into|entered|reached|celebrating) (?:the year )?20\d\d (?:now|yet|already)|"
    r"is it (?:already )?(?:the year )?20\d\d(?: yet)?|"
    r"(?:who|where|anyone|anybody|anywhere|places|countries|cities|already|still)\b.{0,50}"
    r"\b(?:in|into|entered|reached|celebrating) (?:the year )?20\d\d)\b", re.I)
CLOCK_QUERY = re.compile(r"\b(?:time|clock|date|today|now|utc|gmt|hour|ahead|behind)\b", re.I)


@lru_cache(maxsize=1)
def _zone_names():
    """Only match installed names. Never pass free-form message text to ZoneInfo."""
    names = {}
    for key in sorted(available_timezones()):
        if '/' in key and not key.startswith(('posix/', 'right/')):
            names[key.lower()] = key
            city = key.rsplit('/', 1)[1].lower().replace('_', ' ')
            if len(city) > 3 and key.startswith(('Africa/', 'America/', 'Asia/', 'Atlantic/',
                                                   'Australia/', 'Europe/', 'Indian/', 'Pacific/')):
                names.setdefault(city, key)
    alternatives = '|'.join(map(re.escape, sorted(names, key=len, reverse=True)))
    return names, re.compile(r'\b(?:' + alternatives + r')\b')


def _cities(message):
    world = WORLD_QUERY.search(message)
    if not world and not CLOCK_QUERY.search(message) and '/' not in message:
        return []
    names, pattern = _zone_names()
    cities = []
    normalized = unicodedata.normalize('NFD', message.casefold())
    for match in pattern.finditer(''.join(c for c in normalized if not unicodedata.combining(c))):
        key = names[match[0]]
        if key not in cities:
            cities.append(key)
            if len(cities) == 8:
                break
    if world:
        cities.extend(key for key in WORLD if key not in cities)
    return cities


def clock_context(message, timezone_name=None, *, now=None):
    """Freeze one instant for all conversions, including across DST and year boundaries."""
    instant = now or datetime.now(timezone.utc)
    if instant.utcoffset() is None:
        raise ValueError('The turn clock requires a timezone-aware instant.')
    utc = instant.astimezone(timezone.utc)
    lines = [f'Turn time UTC {utc:%Y-%m-%d %H:%M:%S}.']
    if timezone_name:
        try:
            local = utc.astimezone(ZoneInfo(timezone_name))
        except (ValueError, ZoneInfoNotFoundError):
            timezone_name = None
    if timezone_name:
        lines.append(f'Sender {timezone_name} {local:%A %Y-%m-%d %H:%M:%S %z}.')
    else:
        lines.append(f'Host {utc.astimezone():%A %Y-%m-%d %H:%M:%S %z}. Sender timezone unknown.')
    cities = _cities(message)
    if cities:
        lines.append('Current city examples only. Use these dates directly. Startup logs cannot tell current time.')
        for key in cities:
            try:
                local = utc.astimezone(ZoneInfo(key))
            except ZoneInfoNotFoundError:
                continue
            lines.append(f'{key} {local:%Y-%m-%d %H:%M %z}')
    return '\n'.join(lines)
