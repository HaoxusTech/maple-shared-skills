"""Collect authorized market evidence and publish the private 06:00 holding sheet."""

import argparse
from datetime import datetime, time, timezone
import json
import re
import subprocess
from time import monotonic
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from market_rows import news_windows, normalize_metric, source_link, timestamp
from sec_recent import recent_filings
from sheet import HOME, METRICS, current_revision, holdings_at, private, publish


SEC_LISTINGS='https://www.sec.gov/files/company_tickers_exchange.json'
# EDGAR groups all three separately identified Nasdaq listing tiers under Nasdaq.
SEC_EXCHANGES={
    'XNYS':'NYSE',
    'XNAS':'Nasdaq', 'XNGS':'Nasdaq', 'XNMS':'Nasdaq', 'XNCM':'Nasdaq',
    'XASE':'NYSE American', 'BATS':'Cboe',
}
MAX_SOURCE_BYTES=4*1024*1024


def read_sources(path):
    # Source URLs and issuer identities are deployment/user configuration, not
    # commitments bundled with a shared skill or derived from untrusted news.
    if not path.exists():
        return {}
    private(path.parent)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>64*1024:
        raise ValueError('The holding-sheet source configuration is invalid.')
    choices=json.loads(path.read_bytes())
    if not isinstance(choices,dict):
        raise ValueError('Provide holding-sheet sources by exact exchange and symbol.')
    return choices


def fetch_json(url, deadline):
    remaining=deadline-monotonic()
    if remaining<=0:
        raise TimeoutError('The source collection budget has expired.')
    result=subprocess.run(['/usr/bin/maple-web','fetch',source_link(url)],stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,timeout=min(8,remaining),check=True)
    if len(result.stdout)>MAX_SOURCE_BYTES:
        raise ValueError('The published source exceeds the supported size.')
    return json.loads(result.stdout)


def sec_listings(value):
    fields=value['fields']
    ticker,exchange,issuer=(fields.index(key) for key in ('ticker','exchange','cik'))
    found={}
    for row in value['data']:
        listing=(row[ticker],row[exchange])
        cik=str(row[issuer])
        if re.fullmatch(r'[0-9]{1,10}',cik):
            found.setdefault(listing,set()).add(cik.zfill(10))
    # Keep an ambiguous mapping unavailable rather than choosing an issuer.
    return {listing:next(iter(values)) for listing,values in found.items() if len(values)==1}


def collect(identities, sources, *, cutoff, zone, fetch):
    listings=None
    issuers={}
    observations={}
    for instrument,currency in sorted(identities.items()):
        exchange,symbol=instrument.split(':',1)
        settings=sources.get(instrument,{})
        if not isinstance(settings,dict) or set(settings)-{'market_file','sec_cik'}:
            raise ValueError('Use market_file and sec_cik for a holding-sheet source.')
        data={}
        market={}
        if settings.get('market_file'):
            try:
                market=fetch(settings['market_file'])
                if (not isinstance(market,dict) or market.get('schema')!='holding-observations/v1'
                        or market.get('instrument_id')!=instrument or market.get('currency')!=currency):
                    raise ValueError('The market document does not match the held listing.')
            except (OSError,ValueError,TypeError,subprocess.SubprocessError):
                market={}
        try:
            market_current=timestamp(market.get('through'))>=cutoff
        except ValueError:
            market_current=False
        for kind in METRICS:
            try:
                metric=normalize_metric(market.get(kind),cutoff=cutoff,currency=currency,kind=kind)
                if metric['status']=='observed' and not market_current:
                    metric={**metric,'status':'stale','reason':'The source did not confirm freshness through this cutoff.'}
                data[kind]=metric
            except (ValueError,TypeError):
                data[kind]={'status':'unavailable','reason':'The source did not confirm this metric for the holding.'}
            if kind not in market:
                data[kind]={'status':'unavailable','reason':('The configured market source supplied no verified value.'
                                                             if settings.get('market_file')
                                                             else 'No market source is configured for this holding.')}
        headlines=market.get('headlines',[])
        coverage=market.get('coverage')
        try:
            news_windows(headlines,coverage,cutoff=cutoff,local_zone=zone)
        except (ValueError,TypeError):
            headlines,coverage=[],None

        sec_exchange=SEC_EXCHANGES.get(exchange)
        cik=settings.get('sec_cik')
        if cik is None and sec_exchange is not None:
            if listings is None:
                try:
                    listings=sec_listings(fetch(SEC_LISTINGS))
                except (OSError,ValueError,IndexError,KeyError,TypeError,subprocess.SubprocessError):
                    listings={}
            cik=listings.get((symbol,sec_exchange))
        if cik is not None:
            try:
                if not isinstance(cik,str) or not re.fullmatch(r'[0-9]{10}',cik):
                    raise ValueError('Use a ten-digit SEC issuer ID.')
                if cik not in issuers:
                    issuers[cik]=fetch(f'https://data.sec.gov/submissions/CIK{cik}.json')
                issuer=issuers[cik]
                if sec_exchange is not None and (symbol,sec_exchange) not in zip(issuer['tickers'],issuer['exchanges']):
                    raise ValueError('The SEC listing differs from the held exchange and symbol.')
                headlines=[*headlines,*recent_filings(issuer,cik=cik,symbol=symbol,cutoff=cutoff)['headlines']]
            except (OSError,ValueError,IndexError,KeyError,TypeError,subprocess.SubprocessError):
                pass
        observations[instrument]={**data,'headlines':headlines,'coverage':coverage}
    return observations


def scheduled_cutoff(now, zone):
    cutoff=datetime.combine(now.astimezone(zone).date(),time(6),tzinfo=zone)
    if now<cutoff:
        raise ValueError('The 06:00 local holding-sheet refresh is not due.')
    return cutoff.astimezone(timezone.utc)


def refresh(now,zone,*,fetch):
    cutoff=scheduled_cutoff(now,zone)
    revision=current_revision()
    identities=holdings_at(revision)
    sources=read_sources(HOME/'syrup'/'sheet-sources.json')
    observations=collect(identities,sources,cutoff=cutoff,zone=zone,fetch=fetch)
    return publish(revision=revision,cutoff=cutoff,local_zone=zone,observations=observations)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zone',required=True,help='Verified IANA local time zone')
    args=parser.parse_args()
    try:
        # The managed call allows 45 seconds. Reserve time for private readback
        # and publication after sequential, bounded source retrieval.
        deadline=monotonic()+28
        result=refresh(datetime.now(timezone.utc),ZoneInfo(args.zone),fetch=lambda url:fetch_json(url,deadline))
    except (OSError,ValueError,KeyError,ZoneInfoNotFoundError,subprocess.SubprocessError) as error:
        reason=str(error) if type(error) is ValueError else 'The scheduled holding sheet could not be confirmed.'
        parser.exit(1,reason+'\n')
    print(json.dumps({'local_date':result['local_date'],'holdings':len(result['holdings']),
                      'metrics_unavailable':sum(metric['status']!='observed' for row in result['holdings']
                                               for metric in row['metrics'].values()),
                      'news_windows_partial':sum(window['coverage']=='partial' for row in result['holdings']
                                                 for window in row['news'].values())}))


if __name__=='__main__':
    main()
