"""Normalize sourced observations shared by Syrup's finance modules."""

from calendar import monthrange
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlsplit, urlunsplit
import re


def timestamp(value):
    if not isinstance(value,str):
        raise ValueError('Use an observation timestamp with its UTC offset.')
    try:
        result=datetime.fromisoformat(value)
    except ValueError:
        raise ValueError('Use an observation timestamp with its UTC offset.') from None
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('Use an observation timestamp with its UTC offset.')
    return result.astimezone(timezone.utc)


def decimal_value(value):
    if not isinstance(value,str) or not re.fullmatch(r'[+-]?[0-9]{1,24}(?:\.[0-9]{1,16})?',value):
        raise ValueError('A market value must be a decimal string.')
    try:
        return Decimal(value)
    except InvalidOperation:
        raise ValueError('A market value must be a decimal string.') from None


def source_link(url):
    if not isinstance(url,str) or len(url)>2048 or any(char.isspace() or char in '<>\\' for char in url):
        raise ValueError('A valid HTTPS source link is required.')
    target=urlsplit(url)
    if target.scheme!='https' or not target.hostname or target.username is not None or target.password is not None:
        raise ValueError('A valid HTTPS source link is required.')
    if any(key.casefold() in ('apikey','api_key','access_token','token','signature','key')
           for key,_ in parse_qsl(target.query,keep_blank_values=True)):
        raise ValueError('Source links cannot contain credentials.')
    return urlunsplit(('https',target.netloc.lower(),target.path or '/',target.query,''))


def normalize_metric(row, *, cutoff, currency, kind):
    if row is None:
        return {'status':'unavailable','reason':'No observation was supplied.'}
    if not isinstance(row,dict) or row.get('status') not in ('observed','unavailable','not_applicable','stale'):
        raise ValueError('A market metric needs a source status.')
    status=row['status']
    if status in ('unavailable','not_applicable'):
        if not isinstance(row.get('reason'),str) or not row['reason'].strip():
            raise ValueError('Give a reason for the missing metric.')
        return {'status':status,'reason':row['reason'][:200]}
    observed,retrieved=timestamp(row.get('as_of')),timestamp(row.get('retrieved_at'))
    if observed>cutoff or retrieved<observed:
        raise ValueError('The observation times do not match the sheet cutoff.')
    value=decimal_value(row.get('value'))
    if value<=0:
        raise ValueError('For a nonpositive or unavailable metric, provide a reason instead of a value.')
    unit='ratio' if kind=='pe' else currency
    if row.get('unit')!=unit:
        raise ValueError('The market observation currency or unit differs from the holding.')
    basis=row.get('basis')
    allowed={'price':('completed_close','intraday'),'pe':('trailing_12_months',),'market_cap':('source_reported',)}
    if basis not in allowed[kind]:
        raise ValueError('Provide the calculation or observation basis.')
    result={'status':status,'value':format(value,'f'),'unit':unit,'basis':basis,
            'as_of':observed.isoformat(),'retrieved_at':retrieved.isoformat(),'source':source_link(row.get('source'))}
    if status=='stale':
        reason=row.get('reason')
        if not isinstance(reason,str) or not reason.strip():
            raise ValueError('Give a reason for the stale metric.')
        result['reason']=reason[:200]
    return result


def window_starts(cutoff, local_zone):
    local=cutoff.astimezone(local_zone)

    def months_ago(count):
        year,month=divmod(local.year*12+local.month-1-count,12)
        month+=1
        return local.replace(year=year,month=month,day=min(local.day,monthrange(year,month)[1])).astimezone(timezone.utc)

    return {'1 day':cutoff-timedelta(days=1),'3 days':cutoff-timedelta(days=3),
            '1 month':months_ago(1),'1 year':months_ago(12)}


def news_windows(headlines, coverage, *, cutoff, local_zone):
    if not isinstance(headlines,list):
        raise ValueError('News evidence must be a list.')
    if coverage is None:
        coverage_start=coverage_end=None
    elif isinstance(coverage,dict):
        coverage_start,coverage_end=timestamp(coverage.get('from')),timestamp(coverage.get('through'))
        if coverage_end<coverage_start:
            raise ValueError('News coverage dates are out of order.')
    else:
        raise ValueError('Provide the dates covered by the news source.')
    rows=[]
    for item in headlines:
        if not isinstance(item,dict):
            raise ValueError('News evidence must contain dated stories.')
        published=timestamp(item.get('published_at'))
        title=item.get('title')
        summary=item.get('summary')
        if not isinstance(title,str) or not title.strip() or summary is not None and not isinstance(summary,str):
            raise ValueError('News evidence needs a headline and optional plain-text summary.')
        event=item.get('event_key')
        if event is not None and (not isinstance(event,str) or not event.strip() or len(event)>160):
            raise ValueError('Use a short identifier for matching stories about the same event.')
        rows.append((published,source_link(item.get('source')),event,title[:240],summary[:600] if summary else None))
    rows.sort(key=lambda item:(item[0],item[1]),reverse=True)
    result={}
    for label,start in window_starts(cutoff,local_zone).items():
        seen_links=set()
        seen_events=set()
        selected=[]
        for published,link,event,title,summary in rows:
            if (not start<published<=cutoff or link in seen_links or event is not None and event in seen_events):
                continue
            seen_links.add(link)
            if event is not None: seen_events.add(event)
            selected.append({'published_at':published.isoformat(),'source':link,'title':title,'summary':summary})
        complete=coverage_start is not None and coverage_start<=start and coverage_end>=cutoff
        result[label]={'from_exclusive':start.isoformat(),'through_inclusive':cutoff.isoformat(),
                       'coverage':'complete' if complete else 'partial','stories':selected}
    return result
