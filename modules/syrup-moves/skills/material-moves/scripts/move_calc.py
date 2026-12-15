"""Deterministic material-move calculations over calendar-aligned price history."""

from bisect import bisect_left
from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal, localcontext
import re
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo


BASIS='split_adjusted_to_last_included_session'
MATERIAL=Decimal(5)
FACT_KINDS=('issuer','macro','sector','peer')
ESTIMATED_UNITS='recorded_units_at_both_closes'


def as_date(value):
    if not isinstance(value,str):
        raise ValueError('An exchange session date is required.')
    result=date.fromisoformat(value)
    if result.isoformat()!=value:
        raise ValueError('Use YYYY-MM-DD for exchange session dates.')
    return result


def as_time(value):
    if not isinstance(value,str):
        raise ValueError('A dated observation with a UTC offset is required.')
    result=datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('A dated observation with a UTC offset is required.')
    return result.astimezone(timezone.utc)


def decimal(value, *, allow_zero=False):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,35}(?:\.[0-9]{1,55})?',value):
        raise ValueError('Supply a positive decimal string for the observation.')
    result=Decimal(value)
    if result<0 or (not allow_zero and result==0):
        raise ValueError('A close must be positive.')
    return result


def percentage(after,before):
    with localcontext() as context:
        context.prec=120
        return (after/before-1)*100


def display_decimal(value):
    with localcontext() as context:
        context.prec=120
        return format(value.quantize(Decimal('0.0001')),'f')


def qualifies(after,before):
    with localcontext() as context:
        context.prec=120
        return abs(after-before)*100>before*MATERIAL


def source(url):
    if not isinstance(url,str) or len(url)>2048 or any(char.isspace() or char in '<>\\' for char in url):
        raise ValueError('A public HTTPS source link is required.')
    value=urlsplit(url)
    if value.scheme!='https' or not value.hostname or value.username is not None or value.password is not None:
        raise ValueError('A public HTTPS source link is required.')
    if any(key.casefold() in ('apikey','api_key','access_token','token','signature','key')
           for key,_ in parse_qsl(value.query,keep_blank_values=True)):
        raise ValueError('A source link cannot contain credentials.')
    return url


def month_target(session,months):
    year,month=divmod(session.year*12+session.month-1+months,12)
    month+=1
    return date(year,month,min(session.day,monthrange(year,month)[1]))


def returns(day,calendar,prices):
    outcomes=[]
    for months in (1,6,12):
        target=month_target(day,months)
        index=bisect_left(calendar,target)
        matched=calendar[index] if index<len(calendar) else None
        if matched is None:
            status,value='pending',None
        elif matched not in prices:
            status,value='missing_close',None
        else:
            status,value='observed',display_decimal(percentage(prices[matched],prices[day]))
        outcomes.append({'months':months,'target':target.isoformat(),
                         'session':matched.isoformat() if matched else None,
                         'return_pct':value,'status':status})
    return outcomes


def comparisons(current_move,previous_day,calendar,prices,citation):
    """Rank by distance from today's move before looking at forward returns."""
    candidates=[]
    with localcontext() as context:
        context.prec=120
        for earlier,day in zip(calendar,calendar[1:]):
            if day>previous_day: break
            if earlier not in prices or day not in prices: continue
            before,after=prices[earlier],prices[day]
            if not qualifies(after,before) or (after>before)!=(current_move>0): continue
            change=percentage(after,before)
            candidates.append((abs(change-current_move),-day.toordinal(),day,change))
    selected=[]
    for _,_,day,change in sorted(candidates)[:3]:
        horizons=returns(day,calendar,prices)
        end=next((as_date(row['session']) for row in horizons if row['months']==12 and row['session']),
                 month_target(day,12))
        points=[{'session':session.isoformat(),'days':(session-day).days,
                 'index':display_decimal(percentage(prices[session],prices[day])+100) if session in prices else None}
                for session in calendar[bisect_left(calendar,day):bisect_left(calendar,end)+1] if session<=end]
        selected.append({'session':day.isoformat(),'move_pct':display_decimal(change),
                         'event_close':format(prices[day],'f'),'source':citation,'returns':horizons,
                         'indexed_path':points})
    return selected


def evidence(rows, *, after, through, opinion=False):
    if not isinstance(rows,list):
        raise ValueError('Dated evidence must be a list.')
    result=[]
    for row in rows:
        published=as_time(row['observed_at'])
        if not after<published<=through: continue
        content=row.get('text')
        label=row.get('publisher' if opinion else 'kind')
        if not isinstance(content,str) or not content.strip() or not isinstance(label,str) or not label.strip():
            raise ValueError('An observation needs a label, evidence text and a source.')
        if not opinion and label not in FACT_KINDS:
            raise ValueError('Use issuer, macro, sector or peer for a contemporaneous observation.')
        result.append({'publisher' if opinion else 'kind':label[:120],
                       'observed_at':published.isoformat(),'text':content[:800],'source':source(row['source'])})
    return sorted(result,key=lambda row:(row['observed_at'],row['source']))


def assess(instrument, currency, entry, cutoff):
    result={'instrument_id':instrument,'currency':currency}
    if not entry:
        return {**result,'status':'incomplete','reason':'No observations were supplied.'}
    status=entry.get('market_status')
    if status=='closed':
        return {**result,'status':'closed','reason':'The exchange calendar shows no new reporting session.',
                'calendar_source':source(entry['calendar_source'])}
    if status!='completed':
        return {**result,'status':'incomplete','reason':'A completed exchange session was not confirmed.'}
    today=as_date(entry['latest_session'])
    prior=as_date(entry['previous_session'])
    through=as_time(entry['latest_close_at'])
    after=as_time(entry['previous_close_at'])
    retrieved=as_time(entry['retrieved_at'])
    if prior>=today or not after<through<=cutoff or retrieved<through:
        return {**result,'status':'incomplete','reason':'The exchange closes are outside the report cutoff.'}
    history=entry.get('history')
    if not isinstance(history,dict) or history.get('basis')!=BASIS or history.get('currency',currency)!=currency:
        return {**result,'status':'incomplete','reason':'The report needs split-adjusted prices in the listing currency.'}
    market=ZoneInfo(history['market_zone'])
    if through.astimezone(market).date()!=today or after.astimezone(market).date()!=prior:
        return {**result,'status':'incomplete','reason':'The close timestamps differ from the exchange sessions.'}
    calendar=[as_date(day) for day in entry['calendar_sessions']]
    if len(calendar)<2 or calendar!=sorted(set(calendar)) or calendar[-2:]!=[prior,today]:
        return {**result,'status':'incomplete','reason':'The latest two trading sessions were not confirmed.'}
    prices={}
    for row in history['sessions']:
        session=as_date(row['session'])
        if session in prices or session>today:
            raise ValueError('The price history contains duplicates or observations after the cutoff.')
        prices[session]=decimal(row['split_adjusted_close'])
    if today not in prices or prior not in prices:
        return {**result,'status':'incomplete','reason':'A required recent close is missing or stale.'}
    cited=source(history['source'])
    before,after_price=prices[prior],prices[today]
    result.update(basis=BASIS,session=today.isoformat(),previous_session=prior.isoformat(),
                  latest_close=format(after_price,'f'),previous_close=format(before,'f'),
                  latest_close_at=through.isoformat(),previous_close_at=after.isoformat(),
                  retrieved_at=retrieved.isoformat(),source=cited,calendar_source=source(entry['calendar_source']))
    change=percentage(after_price,before)
    result['move_pct']=display_decimal(change)
    if not qualifies(after_price,before):
        return {**result,'status':'within_threshold'}
    return {**result,'status':'material','comparisons':comparisons(change,prior,calendar,prices,cited),
            'facts':evidence(entry.get('facts',[]),after=after,through=through),
            'opinions':evidence(entry.get('opinions',[]),after=after,through=cutoff,opinion=True)}


def weight_change(valuation, instruments, cutoff):
    """Compare dated amounts already converted to one stated currency."""
    if not valuation:
        return {'status':'unavailable','reason':'Two dated portfolio valuations are needed.'}
    currency=valuation.get('currency')
    if not isinstance(currency,str) or not re.fullmatch(r'[A-Z]{3}',currency):
        raise ValueError('Use one reporting currency for both valuations.')
    first,last=valuation['previous'],valuation['current']
    from_time,to_time=as_time(first['as_of']),as_time(last['as_of'])
    if not from_time<to_time<=cutoff:
        raise ValueError('Portfolio valuations are outside the report cutoff.')
    result={'currency':currency,'as_of':[from_time.isoformat(),to_time.isoformat()]}
    result['sources']=[source(snapshot['source']) if snapshot.get('source') else None for snapshot in (first,last)]
    snapshots=[]
    for snapshot in (first,last):
        grouped={key:{} for key in ('holding','sector','currency')}
        rows={}
        missing=[]
        for item in snapshot['positions']:
            key=item['instrument_id']
            if key in rows:
                raise ValueError('A valuation contains a duplicate holding.')
            if item.get('value') is None:
                missing.append(key)
                rows[key]=Decimal(0)
                continue
            if item.get('value_currency')!=currency:
                raise ValueError('Each portfolio value needs the stated reporting currency.')
            amount=decimal(item['value'],allow_zero=True)
            rows[key]=amount
            with localcontext() as context:
                context.prec=120
                for dimension,label in (('holding',key),('sector',item.get('sector') or 'Unclassified'),
                                        ('currency',item.get('exposure_currency') or 'Unclassified')):
                    group=grouped[dimension]
                    group[label]=group.get(label,Decimal(0))+amount
        absent=set(instruments)-set(rows) if snapshot is last else set()
        missing.extend(sorted(absent))
        snapshots.append((rows,grouped,missing))
    result['coverage']=[{'valued':len(rows)-sum(symbol in rows for symbol in missing),'missing':missing}
                        for rows,_,missing in snapshots]
    if (not all(snapshot.get('complete') is True for snapshot in (first,last))
            or any(missing for _,_,missing in snapshots)):
        return {**result,'status':'partial','reason':'Coverage is incomplete, so full portfolio percentages are unavailable.'}
    keys,result_rows=('holding','sector','currency'),[]
    with localcontext() as context:
        context.prec=120
        totals=[sum(rows.values(),Decimal(0)) for rows,_,_ in snapshots]
        if not all(totals):
            return {**result,'status':'partial','reason':'Two positive portfolio totals are required.'}
        for dimension in keys:
            old,new=[grouped[dimension] for _,grouped,_ in snapshots]
            for label in sorted(set(old)|set(new)):
                previous=old.get(label,Decimal(0))*100/totals[0]
                current=new.get(label,Decimal(0))*100/totals[1]
                result_rows.append({'dimension':dimension,'name':label,'previous_pct':display_decimal(previous),
                                    'current_pct':display_decimal(current),'change_pp':display_decimal(current-previous)})
    return {**result,'status':'observed','exposures':result_rows}


def estimated_value(units, close, day, listing, target, rates):
    with localcontext() as context:
        context.prec=180
        value=units*decimal(close)
        if listing!=target:
            references=rates.get(day,{})
            listing_rate=Decimal(1) if listing=='EUR' else decimal(references.get(listing))
            target_rate=Decimal(1) if target=='EUR' else decimal(references.get(target))
            value=(value*target_rate/listing_rate).quantize(Decimal('1e-24'))
        result=format(value,'f')
        decimal(result,allow_zero=True)
        return result


def estimated_weights(holdings, results, cutoff, local_day, *, reporting_currency=None, fx=None):
    """Estimate the change using the same recorded share count at both closes."""
    checked={row['instrument_id']:row for row in results if row['status'] in ('material','within_threshold')}
    if not checked:
        return weight_change(None,(),cutoff)
    currencies={position['currency'] for position in holdings}
    if reporting_currency is None:
        if len(currencies)!=1:
            return {'status':'unavailable',
                    'reason':'Position values in one reporting currency are needed to compare these holdings.'}
        reporting_currency,=currencies
    rates=fx['rates'] if fx else {}
    currency=reporting_currency
    prior=max(as_time(row['previous_close_at']) for row in checked.values())
    latest=max(as_time(row['latest_close_at']) for row in checked.values())
    if prior>=min(as_time(row['latest_close_at']) for row in checked.values()):
        return {'status':'unavailable','reason':'The holdings do not have comparable closing sessions.'}
    snapshots=({'as_of':prior.isoformat(),'complete':True,'positions':[]},
               {'as_of':latest.isoformat(),'complete':True,'positions':[]})
    inputs=[]
    for position in sorted(holdings,key=lambda row:row['instrument_id']):
        instrument=position['instrument_id']
        row=checked.get(instrument)
        values=(None,None)
        if row is not None and position.get('units') is not None:
            try:
                units=decimal(position['units'])
                recorded=as_date(position.get('as_of'))
                if recorded>local_day:
                    raise ValueError('The share count is dated after this report.')
            except (ValueError, ArithmeticError):
                pass
            else:
                amounts=[]
                for close,day in (('previous_close','previous_session'),('latest_close','session')):
                    try:
                        value=estimated_value(units,row[close],row[day],position['currency'],currency,rates)
                    except (ValueError, ArithmeticError):
                        value=None
                    amounts.append(value)
                values=amounts
                if any(value is not None for value in values):
                    inputs.append({'instrument_id':instrument,'units':position['units'],
                                   'units_as_of':recorded.isoformat(),'source':row['source']})
        for snapshot,value in zip(snapshots,values):
            snapshot['positions'].append({'instrument_id':instrument,'value':value,'value_currency':currency,
                                          'exposure_currency':position['currency'],'sector':None})
    risk=weight_change({'currency':currency,'previous':snapshots[0],'current':snapshots[1]},
                       (position['instrument_id'] for position in holdings),cutoff)
    if 'exposures' in risk:
        risk['exposures']=[row for row in risk['exposures'] if row['dimension']!='sector']
    risk.update(basis=ESTIMATED_UNITS, position_inputs=inputs)
    if currencies != {currency}:
        risk['fx']=fx
        if any(day['missing'] for day in risk.get('coverage',[])):
            risk['reason']='Some positions lack a verified close, share count or same-date exchange rate.'
    return risk
