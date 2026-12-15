"""Turn a public EDGAR submissions response into dated issuer evidence."""

import argparse
from datetime import date
import json
import re
import sys

from market_rows import timestamp


FORMS={'8-K':'Current report','10-Q':'Quarterly report','10-K':'Annual report',
       '6-K':'Foreign issuer report','20-F':'Annual foreign issuer report',
       '40-F':'Annual Canadian issuer report'}

TOPICS={'1.01':'a material agreement',
        '1.02':'termination of a material agreement',
        '1.03':'bankruptcy or receivership',
        '1.05':'a material cybersecurity incident',
        '2.01':'a completed acquisition or asset disposal',
        '2.02':'operating results and financial condition',
        '2.03':'a new financial obligation',
        '2.04':'an event affecting an existing financial obligation',
        '2.05':'exit or disposal costs',
        '2.06':'a material impairment',
        '3.01':'exchange listing status',
        '3.02':'unregistered equity sales',
        '3.03':'changes to security-holder rights',
        '4.01':'a change of auditor',
        '4.02':'financial statements or audit work that should no longer be relied on',
        '5.01':'a change in control',
        '5.02':'board or executive changes or compensation',
        '5.03':'charter, bylaws or fiscal-year changes',
        '5.07':'shareholder voting results'}


def optional_column(recent, key, count):
    values=recent.get(key)
    return values if isinstance(values,list) and len(values)==count else [None]*count


def filing_summary(form, report_date, item_codes, accepted):
    if form=='8-K' and isinstance(item_codes,str):
        known=dict.fromkeys(code.strip() for code in item_codes.split(',') if code.strip() in TOPICS)
        if known:
            return 'Topics listed in the filing: '+'; '.join(TOPICS[code] for code in known)+'.'
    if form in ('10-K','10-Q','20-F','40-F') and isinstance(report_date,str):
        try:
            period=date.fromisoformat(report_date)
        except ValueError:
            return None
        if period.isoformat()==report_date and period<=accepted.date():
            return f'Financial reporting period ended {report_date}.'
    return None


def recent_filings(data, *, cik, symbol, cutoff):
    if (not re.fullmatch(r'[0-9]{10}',cik) or not isinstance(data,dict)
            or str(data.get('cik','')).lstrip('0')!=cik.lstrip('0')
            or symbol not in data.get('tickers',[])):
        raise ValueError('The SEC profile did not confirm the requested issuer and symbol.')
    recent=data['filings']['recent']
    fields=[recent[key] for key in ('form','acceptanceDateTime','accessionNumber','primaryDocument')]
    report_dates=optional_column(recent,'reportDate',len(fields[0]))
    items=optional_column(recent,'items',len(fields[0]))
    result=[]
    for form,accepted,accession,document,report_date,item_codes in zip(*fields,report_dates,items,strict=True):
        if not all(isinstance(value,str) for value in (form,accession,document)):
            continue
        base=form.removesuffix('/A')
        if base not in FORMS or not accepted:
            continue
        try:
            published=timestamp(accepted)
        except ValueError:
            continue
        if published>cutoff:
            continue
        if (not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}',accession)
                or not re.fullmatch(r'[A-Za-z0-9._-]+\.(?:htm|html|txt)',document)):
            continue
        path=f"{int(cik)}/{accession.replace('-','')}/{document}"
        label='Amended '+FORMS[base].lower() if form.endswith('/A') else FORMS[base]
        result.append({'title':f'{symbol} filed Form {form} · {label}',
                       'published_at':published.isoformat(),
                       'source':'https://www.sec.gov/Archives/edgar/data/'+path,
                       'event_key':'sec:'+accession,
                       'summary':filing_summary(base,report_date,item_codes,published)})
    # An official filing index does not establish complete market-news coverage.
    return {'headlines':result}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cik',required=True)
    parser.add_argument('--symbol',required=True)
    parser.add_argument('--cutoff',required=True)
    args=parser.parse_args()
    raw=sys.stdin.buffer.read(4*1024*1024+1)
    try:
        if len(raw)>4*1024*1024:
            raise ValueError('The filings response exceeded the size limit.')
        result=recent_filings(json.loads(raw),cik=args.cik,symbol=args.symbol,cutoff=timestamp(args.cutoff))
    except (ValueError,KeyError,TypeError,AttributeError) as error:
        parser.exit(1,(str(error) if type(error) is ValueError else 'No verified issuer evidence was available.')+'\n')
    print(json.dumps(result,separators=(',',':')))


if __name__=='__main__':
    main()
