"""Collect ECB statistics for indicative currency conversions in the move report."""

import csv
from subprocess import SubprocessError
from datetime import datetime, time
from io import StringIO
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from move_calc import as_date, decimal


ECB_SERIES = 'https://data-api.ecb.europa.eu/service/data/EXR/D.'
PUBLISH_TIME = time(16)
ECB_ZONE = ZoneInfo('Europe/Berlin')


def currency_code(value):
    if not (len(value) == 3 and value.isascii() and value.isalpha() and value.isupper()):
        raise ValueError('Use a three-letter reporting currency such as CAD.')
    return value


def collect_reference_rates(holdings, observations, reporting_currency, cutoff, fetch):
    """Fetch one range of reference observations without sharing listings or quantities."""
    listing_currencies = {row['currency'] for row in holdings['holdings']}
    if not listing_currencies - {reporting_currency}:
        return None
    completed = [row for row in observations.values() if row['market_status'] == 'completed']
    days = {as_date(row[field]) for row in completed for field in ('previous_session', 'latest_session')}
    # Avoid treating today's still unpublished value as available for an earlier cutoff.
    days = {day for day in days if datetime.combine(day, PUBLISH_TIME, ECB_ZONE) <= cutoff}
    if not days:
        return None
    currencies = (listing_currencies | {reporting_currency}) - {'EUR'}
    query = urlencode({'startPeriod':min(days).isoformat(), 'endPeriod':max(days).isoformat(),
                       'format':'csvdata'})
    url = ECB_SERIES + '+'.join(sorted(currencies)) + '.EUR.SP00.A?' + query
    try:
        rates = read_observations(fetch(url), currencies, days)
    except (OSError, SubprocessError, csv.Error, ValueError):
        rates = {}
    return {'provider':'ECB statistics', 'source':url, 'rates':rates}


def read_observations(raw, currencies, days):
    rates = {}
    for row in csv.DictReader(StringIO(raw.decode('utf-8-sig'))):
        currency = row.get('CURRENCY')
        if (currency not in currencies or row.get('KEY') != f'EXR.D.{currency}.EUR.SP00.A'
                or row.get('OBS_STATUS') != 'A' or row.get('UNIT_MULT') != '0'):
            continue
        day = as_date(row.get('TIME_PERIOD'))
        if day not in days:
            continue
        value = row.get('OBS_VALUE')
        decimal(value)
        observations = rates.setdefault(day.isoformat(), {})
        if observations.setdefault(currency, value) != value:
            raise ValueError('The ECB returned two values for the same reference observation.')
    return rates
