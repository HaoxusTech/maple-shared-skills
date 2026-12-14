"""Read Alpha Vantage adjusted-daily evidence obtained through Maple InkBox."""

import argparse
from datetime import date
from decimal import Decimal, localcontext
import json
import sys
from zoneinfo import ZoneInfo

from market_rows import decimal_value, source_link, timestamp


def daily_history(payload, *, provider_symbol, through, source):
    """Restate raw closes for splits only, ignoring cash dividend adjustments."""
    if not isinstance(payload,dict):
        raise ValueError('The market provider did not return a daily history.')
    metadata=payload.get('Meta Data',{})
    points=payload.get('Time Series (Daily)')
    if (not isinstance(metadata,dict) or metadata.get('2. Symbol')!=provider_symbol
            or not isinstance(points,dict)):
        raise ValueError('No daily history for the selected provider symbol. Check data access and limits.')
    source=source_link(source)
    zone=metadata['5. Time Zone']
    market_zone=ZoneInfo('America/New_York' if zone=='US/Eastern' else zone)
    result=[]
    with localcontext() as context:
        context.prec=50
        later_splits=Decimal(1)
        for day,observation in sorted(points.items(),reverse=True):
            session=date.fromisoformat(day)
            if session>through: continue
            raw=decimal_value(observation['4. close'])
            factor=decimal_value(observation['8. split coefficient'])
            if raw<=0 or factor<=0:
                raise ValueError('The source supplied a nonpositive close or split coefficient.')
            result.append({'session':session.isoformat(),'raw_close':format(raw,'f'),
                           'split_adjusted_close':format(raw/later_splits,'f')})
            later_splits*=factor
    if not result:
        raise ValueError('No daily observations were available through the chosen session.')
    return {'basis':'split_adjusted_to_last_included_session','market_zone':market_zone.key,
            'provider_symbol':provider_symbol,'source':source,'sessions':list(reversed(result))}


def sheet_price(history, *, close_time, retrieved_at, currency):
    """Project one completed close using the verified exchange session close."""
    session=history['sessions'][-1]
    close=timestamp(close_time)
    if close.astimezone(ZoneInfo(history['market_zone'])).date().isoformat()!=session['session']:
        raise ValueError('The exchange close must refer to the most recent included session.')
    observed=timestamp(retrieved_at)
    if close>observed:
        raise ValueError('The most recent included session is still open.')
    return {'status':'observed','value':session['raw_close'],'unit':currency,'basis':'completed_close',
            'as_of':close.isoformat(),'retrieved_at':observed.isoformat(),'source':history['source']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider-symbol',required=True)
    parser.add_argument('--through',required=True,type=date.fromisoformat)
    parser.add_argument('--source',required=True,help='Public provenance link without credentials')
    parser.add_argument('--close-time')
    parser.add_argument('--retrieved-at')
    parser.add_argument('--currency')
    args=parser.parse_args()
    try:
        raw=sys.stdin.buffer.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:
            raise ValueError('Daily history exceeded the size limit.')
        history=daily_history(json.loads(raw),provider_symbol=args.provider_symbol,
                              through=args.through,source=args.source)
        result={'history':history}
        if any((args.close_time,args.retrieved_at,args.currency)):
            if not all((args.close_time,args.retrieved_at,args.currency)):
                raise ValueError('A sheet price needs the close time, retrieval time and currency.')
            result['price']=sheet_price(history,close_time=args.close_time,
                                        retrieved_at=args.retrieved_at,currency=args.currency)
    except (ValueError,KeyError,TypeError,ArithmeticError) as error:
        parser.exit(1,(str(error) if type(error) is ValueError else 'The daily market data could not be normalized.')+'\n')
    print(json.dumps(result,separators=(',',':')))


if __name__=='__main__':
    main()
