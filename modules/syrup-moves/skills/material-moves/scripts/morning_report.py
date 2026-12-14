"""Prepare a private Syrup move report for the existing 08:00 managed script job."""

import argparse
from datetime import datetime, time, timedelta, timezone
import json
import os
import stat
import subprocess
from time import monotonic
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from move_calc import BASIS, as_date, as_time, evidence, source
from moves import HOME, MAX_INPUT, plain_summary, private_dir, private_holdings, projection, write_report
from reference_fx import collect_reference_rates, currency_code


DAILY = time(8)
FETCH_LIMIT = 30


def read_private_json(path, *, limit):
    if not path.parent.is_dir():
        return {}
    private_dir(path.parent)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return {}
    with os.fdopen(descriptor, 'rb') as stream:
        entry = os.fstat(stream.fileno())
        if (not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.geteuid()
                or entry.st_mode & 0o077 or entry.st_nlink != 1 or entry.st_size > limit):
            raise ValueError('Use an owner-only local Syrup configuration file.')
        raw = stream.read(limit+1)
    if len(raw) > limit:
        raise ValueError('The Syrup configuration exceeds its size limit.')
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError('A Syrup configuration must be a JSON object.')
    return parsed


def local_window(now, zone):
    day = now.astimezone(zone).date()
    cutoff = datetime.combine(day, DAILY, tzinfo=zone)
    if now < cutoff:
        raise ValueError('The 08:00 local move report is not due.')
    previous = datetime.combine(day-timedelta(days=1), DAILY, tzinfo=zone)
    return previous.astimezone(timezone.utc), cutoff.astimezone(timezone.utc)


def fetch_bytes(url, deadline):
    remaining = deadline-monotonic()
    if remaining <= 0:
        raise TimeoutError('The source collection budget expired.')
    result = subprocess.run(['/usr/bin/maple-web', 'fetch', source(url)], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=min(8, remaining), check=True)
    if len(result.stdout) > MAX_INPUT:
        raise ValueError('The evidence source exceeds its size limit.')
    return result.stdout


def fetch_json(url, deadline):
    value = json.loads(fetch_bytes(url, deadline))
    if not isinstance(value, dict):
        raise ValueError('A published evidence document must be an object.')
    return value


def session_closes(calendar, instrument, cutoff):
    exchange = instrument.split(':',1)[0]
    if calendar['schema'] != 'exchange-sessions/v1' or calendar['exchange'] != exchange:
        raise ValueError('The exchange calendar does not match the held listing.')
    zone = ZoneInfo(calendar['market_zone'])
    if as_date(calendar['covered_through']) < cutoff.astimezone(zone).date():
        raise ValueError('The exchange calendar does not cover the report cutoff.')
    closes = []
    for row in calendar['sessions']:
        day, close = as_date(row['session']), as_time(row['close_at'])
        if close.astimezone(zone).date() != day or closes and (day <= closes[-1][0] or close <= closes[-1][1]):
            raise ValueError('Exchange closes must be ordered and match their session dates.')
        closes.append((day,close))
    return [row for row in closes if row[1] <= cutoff]


def evidenced_rows(rows, *, prior_close, through, opinion):
    if not isinstance(rows,list):
        return []
    accepted=[]
    for row in rows:
        try:
            accepted.extend(evidence([row],after=prior_close,through=through,opinion=opinion))
        except (ValueError,TypeError,KeyError,AttributeError):
            continue
    return accepted


def collect(holdings, listings, *, start, cutoff, fetch):
    cached = {}
    def read(url):
        url = source(url)
        if url not in cached:
            try:
                cached[url] = fetch(url)
            except (OSError, ValueError, subprocess.SubprocessError):
                cached[url] = None
        return cached[url]

    observations = {}
    for holding in holdings['holdings']:
        instrument, currency = holding['instrument_id'], holding['currency']
        settings = listings.get(instrument)
        if settings is None:
            continue
        try:
            calendar_url = source(settings['calendar'])
            calendar = read(calendar_url)
            closes = session_closes(calendar,instrument,cutoff)
            if not closes:
                continue
            if closes[-1][1] <= start:
                observations[instrument] = {'market_status':'closed','calendar_source':calendar_url}
                continue
            if len(closes) < 2:
                continue
            market = read(settings['market_file'])
            if (market['schema'] != 'holding-observations/v1' or market['instrument_id'] != instrument
                    or market['currency'] != currency):
                continue
            history = market['history']
            if (history['basis'] != BASIS or history['currency'] != currency
                    or ZoneInfo(history['market_zone']) != ZoneInfo(calendar['market_zone'])):
                continue
            (prior,prior_close),(latest,latest_close) = closes[-2:]
            if not latest_close <= as_time(market['retrieved_at']) <= datetime.now(timezone.utc):
                continue
            observations[instrument] = {
                'market_status':'completed','latest_session':latest.isoformat(),'previous_session':prior.isoformat(),
                'latest_close_at':latest_close.isoformat(),'previous_close_at':prior_close.isoformat(),
                'retrieved_at':market['retrieved_at'],'calendar_source':calendar_url,
                'calendar_sessions':[day.isoformat() for day,_ in closes],'history':history,
                'facts':evidenced_rows(market.get('facts'),prior_close=prior_close,through=latest_close,opinion=False),
                'opinions':evidenced_rows(market.get('opinions'),prior_close=prior_close,through=cutoff,opinion=True),
            }
        except (ValueError, TypeError, KeyError, AttributeError, ZoneInfoNotFoundError):
            continue
    return observations


def confirmed_valuation(value, revision, observations, cutoff):
    if value.get('holdings_revision') != revision:
        return None
    completed = [row for row in observations.values() if row['market_status']=='completed']
    if not completed:
        return None
    try:
        valuation = value['valuation']
        previous = as_time(valuation['previous']['as_of'])
        current = as_time(valuation['current']['as_of'])
        latest = [as_time(row['latest_close_at']) for row in completed]
        prior = max(as_time(row['previous_close_at']) for row in completed)
        if prior <= previous < min(latest) and max(latest) <= current <= cutoff:
            return valuation
    except (ValueError, TypeError, KeyError):
        pass
    return None


def refresh(now, zone, *, fetch, reporting_currency=None, fetch_fx=None):
    start, cutoff = local_window(now,zone)
    revision, holdings = private_holdings()
    root = HOME/'syrup'
    config = read_private_json(root/'move-sources.json',limit=64*1024)
    try:
        sheet_sources = read_private_json(root/'sheet-sources.json',limit=64*1024)
    except (OSError,ValueError):
        sheet_sources = {}
    listings = {}
    for instrument, settings in config.items():
        if not isinstance(settings,dict):
            continue
        shared = sheet_sources.get(instrument)
        default_market = shared.get('market_file') if isinstance(shared,dict) else None
        listings[instrument] = {'market_file':default_market,**settings}
    observations = collect(holdings,listings,start=start,cutoff=cutoff,fetch=fetch)
    try:
        valuations = read_private_json(root/'move-valuations.json',limit=MAX_INPUT)
    except (OSError,ValueError):
        valuations = {}
    valuation = confirmed_valuation(valuations,revision,observations,cutoff)
    fx = None
    if valuation is None and reporting_currency and fetch_fx:
        fx = collect_reference_rates(holdings,observations,reporting_currency,cutoff,fetch_fx)
    report = projection({'holdings_revision':revision,'holdings':holdings,'cutoff':cutoff.isoformat(),
                         'zone':zone.key,'observations':observations,'valuation':valuation},replay=False,
                        reporting_currency=reporting_currency,fx=fx)
    path = write_report(root/'moves',report)
    # The reviewed Slack delivery path may consume this receipt in a later step.
    # Report bytes and positions stay in the private home.
    return {'local_date':report['local_date'],'preview':plain_summary(report),
            'report_json':str(path/'report.json'),'report_html':str(path/'report.html'),
            'delivery_candidate':report['delivery_candidate']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zone',required=True,help='Verified IANA local time zone')
    parser.add_argument('--reporting-currency',type=currency_code,help='Currency for estimated portfolio values')
    args = parser.parse_args()
    try:
        deadline = monotonic()+FETCH_LIMIT
        result = refresh(datetime.now(timezone.utc),ZoneInfo(args.zone),fetch=lambda url:fetch_json(url,deadline),
                         reporting_currency=args.reporting_currency,fetch_fx=lambda url:fetch_bytes(url,deadline))
    except (OSError, ValueError, KeyError, TypeError, ZoneInfoNotFoundError, subprocess.SubprocessError):
        parser.exit(1,'The scheduled move report could not be confirmed.\n')
    print(json.dumps(result,separators=(',',':')))


if __name__ == '__main__':
    main()
