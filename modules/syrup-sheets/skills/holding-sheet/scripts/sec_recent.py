"""Turn a public EDGAR submissions response into dated issuer evidence."""

import argparse
import json
import re
import sys

from market_rows import timestamp


FORMS={'8-K':'Current report','10-Q':'Quarterly report','10-K':'Annual report',
       '6-K':'Foreign issuer report','20-F':'Annual foreign issuer report',
       '40-F':'Annual Canadian issuer report'}


def recent_filings(data, *, cik, symbol, cutoff):
    if (not re.fullmatch(r'[0-9]{10}',cik) or not isinstance(data,dict)
            or str(data.get('cik','')).lstrip('0')!=cik.lstrip('0')
            or symbol not in data.get('tickers',[])):
        raise ValueError('The SEC profile did not confirm the requested issuer and symbol.')
    recent=data['filings']['recent']
    fields=[recent[key] for key in ('form','acceptanceDateTime','accessionNumber','primaryDocument')]
    result=[]
    for form,accepted,accession,document in zip(*fields,strict=True):
        base=form.removesuffix('/A')
        if base not in FORMS or not accepted:
            continue
        published=timestamp(accepted)
        if published>cutoff:
            continue
        if (not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}',accession)
                or not re.fullmatch(r'[A-Za-z0-9._-]+\.(?:htm|html|txt)',document)):
            continue
        path=f"{int(cik)}/{accession.replace('-','')}/{document}"
        result.append({'title':f'{symbol} filed Form {form} · {FORMS[base]}',
                       'published_at':published.isoformat(),
                       'source':'https://www.sec.gov/Archives/edgar/data/'+path,
                       'event_key':'sec:'+accession,'summary':None})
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
