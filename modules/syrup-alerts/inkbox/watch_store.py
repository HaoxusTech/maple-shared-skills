"""Transactional price-watch state. Run only with trusted InkBox inputs."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Owner:
    """The provider identity already verified by the calling integration."""

    team: str
    principal: str
    user_id: str

    def __post_init__(self):
        if (not re.fullmatch(r'T[A-Z0-9]{1,31}',self.team)
                or not re.fullmatch(r'[UW][A-Z0-9]{1,31}',self.user_id)
                or not isinstance(self.principal,str) or not self.principal.strip()):
            raise ValueError('A verified owner is required.')

    def parameters(self, rule_id):
        return self.team,self.principal,self.user_id,UUID(str(rule_id))


def amount(value):
    if (not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,28}(?:\.[0-9]{1,20})?',value)
            or Decimal(value)<=0):
        raise ValueError('Use a positive price as a decimal string.')
    return Decimal(value)


def iso_time(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('An observation time with its UTC offset is required.')
    return value.astimezone(timezone.utc)


def citation(url):
    if not isinstance(url,str) or len(url)>320 or any(ord(char)<33 or char in '<>|\\' for char in url):
        raise ValueError('Use a short public HTTPS source link.')
    parsed=urlsplit(url)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError('Use a public HTTPS source link.')
    if any(name.casefold() in ('key','api_key','apikey','token','access_token','signature')
           for name,_ in parse_qsl(parsed.query,keep_blank_values=True)):
        raise ValueError('Public source links cannot contain credentials.')
    return url


def observation(rule,quote,checked_at,*,market_open,max_age):
    if not market_open:
        return 'closed',None
    if quote is None:
        return 'missing',None
    if not isinstance(quote,dict):
        return 'invalid',None
    try:
        if (quote.get('instrument')!=rule['instrument'] or quote.get('currency')!=rule['currency']
                or quote.get('basis')!='intraday_trade'):
            return 'invalid',None
        price=amount(quote.get('price'))
        timestamp=iso_time(quote.get('observed_at'))
        evidence=citation(quote.get('source'))
    except ValueError:
        return 'invalid',None
    if timestamp>checked_at:
        return 'invalid',None
    if checked_at-timestamp>max_age:
        return 'stale',None
    if rule['last_observed'] is not None and timestamp<=rule['last_observed']:
        return 'older',None
    match=price<rule['threshold'] if rule['comparison']=='below' else price>rule['threshold']
    result=('match' if rule['armed'] else 'latched') if match else 'nonmatch'
    return result,(price,timestamp,evidence)


def text_amount(number):
    value=format(number,'f')
    return value.rstrip('0').rstrip('.') if '.' in value else value


def alert_text(rule,price,at,url):
    local=at.astimezone(ZoneInfo(rule['zone']))
    symbol=rule['instrument'].split(':',1)[1]
    observed=local.strftime('%b %d, %H:%M %Z')
    return (f"{symbol} was {text_amount(price)} {rule['currency']}, {rule['comparison']} "
            f"your alert level of {text_amount(rule['threshold'])} {rule['currency']}. "
            f"Observed {observed}. {url}")


class WatchStore:
    """Use an existing trusted PostgreSQL pool. Each state change is scoped to one owner."""

    def __init__(self,pool):
        self.pool=pool

    async def configure(self,owner,rule_id,*,expected,instrument,currency,comparison,threshold,
                        channel,thread_ts,origin,zone,enabled=True):
        if (not re.fullmatch(r'[A-Z0-9]{4}:[A-Z0-9][A-Z0-9./-]{0,23}',instrument)
                or not re.fullmatch(r'[A-Z]{3}',currency) or comparison not in ('below','above')
                or type(enabled) is not bool or not re.fullmatch(r'D[A-Z0-9]{1,31}',channel)
                or not re.fullmatch(r'[0-9]{1,20}\.[0-9]{6}',thread_ts)
                or not re.fullmatch(r'u-[0-9]{4,19}',origin)):
            raise ValueError('Use an exact listing, comparison, currency, and verified private conversation.')
        ZoneInfo(zone)
        price=amount(threshold)
        params=owner.parameters(rule_id)
        definition=(instrument,currency,comparison,price,zone,enabled)
        destination=(channel,thread_ts,origin)
        async with self.pool.acquire() as db, db.transaction():
            if expected is None:
                saved=await db.fetchrow('''INSERT INTO maple_syrup_watch.rule
                    (team,principal,user_id,id,revision,instrument,currency,comparison,threshold,zone,enabled,
                     channel,thread_ts,origin)
                    VALUES ($1,$2,$3,$4,1,$5,$6,$7,$8,$9,$10,$11,$12,$13)
                    ON CONFLICT (team,principal,id) DO NOTHING RETURNING *''',*params,*definition,*destination)
                if saved is not None:
                    return dict(saved)
            row=await self._locked_rule(db,params)
            fields=('instrument','currency','comparison','threshold','zone','enabled')
            if row is None or row['removed'] or (row['channel'],row['thread_ts'],row['origin'])!=destination:
                raise ValueError('The saved price watch is unavailable.')
            if tuple(row[field] for field in fields)==definition:
                return dict(row)
            if row['revision']!=expected:
                raise ValueError('The rule changed. Read it again before editing.')
            changed=tuple(row[field] for field in fields[:4])!=definition[:4]
            saved=await db.fetchrow('''UPDATE maple_syrup_watch.rule SET revision=revision+1,
                instrument=$5,currency=$6,comparison=$7,threshold=$8,zone=$9,enabled=$10,
                armed=CASE WHEN $11 THEN true ELSE armed END,
                last_observed=CASE WHEN $11 THEN NULL ELSE last_observed END,last_hour=NULL,crossing=0
                WHERE team=$1 AND principal=$2 AND user_id=$3 AND id=$4 RETURNING *''',*params,*definition,changed)
            await self._supersede(db,params,row['revision'])
            return dict(saved)

    async def remove(self,owner,rule_id,*,expected):
        params=owner.parameters(rule_id)
        async with self.pool.acquire() as db, db.transaction():
            row=await self._locked_rule(db,params)
            if row is None:
                raise ValueError('The saved price watch is unavailable.')
            if row['removed']:
                return
            if row['revision']!=expected:
                raise ValueError('The rule changed. Read it again before removing it.')
            await db.execute('''UPDATE maple_syrup_watch.rule SET revision=revision+1,enabled=false,removed=true
                WHERE team=$1 AND principal=$2 AND user_id=$3 AND id=$4''',*params)
            await self._supersede(db,params,expected)

    async def scheduled_owners(self,team):
        async with self.pool.acquire() as db:
            return await db.fetch('''SELECT DISTINCT r.team,r.principal,r.user_id FROM maple_syrup_watch.rule r
                WHERE r.team=$1 AND ((r.enabled AND NOT r.removed) OR EXISTS (
                    SELECT 1 FROM maple_syrup_watch.alert a WHERE a.team=r.team AND a.principal=r.principal
                        AND a.rule_id=r.id AND a.state='unconfirmed'))
                ORDER BY r.principal,r.user_id''',team)

    async def list(self,owner):
        async with self.pool.acquire() as db:
            rows=await db.fetch('''SELECT * FROM maple_syrup_watch.rule
                WHERE team=$1 AND principal=$2 AND user_id=$3 AND NOT removed ORDER BY instrument,id''',
                owner.team,owner.principal,owner.user_id)
        return [dict(row) for row in rows]

    async def _locked_rule(self,db,params):
        return await db.fetchrow('''SELECT * FROM maple_syrup_watch.rule
            WHERE team=$1 AND principal=$2 AND user_id=$3 AND id=$4 FOR UPDATE''',*params)

    async def _supersede(self,db,params,revision):
        team,principal,_,rule_id=params
        await db.execute('''UPDATE maple_syrup_watch.alert SET state='superseded'
            WHERE team=$1 AND principal=$2 AND rule_id=$3 AND revision=$4 AND state='pending' ''',
            team,principal,rule_id,revision)

    async def check(self,owner,rule_id,*,revision,checked_at,quote,market_open,max_age):
        params=owner.parameters(rule_id)
        at=iso_time(checked_at)
        hour=at.replace(minute=0,second=0,microsecond=0)
        if type(market_open) is not bool or not isinstance(max_age,timedelta) or not timedelta(0)<max_age<=timedelta(hours=1):
            raise ValueError('A verified session and intraday freshness limit are required.')
        async with self.pool.acquire() as db, db.transaction():
            rule=await self._locked_rule(db,params)
            if rule is None or rule['removed'] or not rule['enabled'] or rule['revision']!=revision:
                return {'state':'inactive'}
            last=rule['last_hour']
            if last is not None and last>=hour:
                return {'state':'duplicate' if last==hour else 'past_hour'}
            skipped=max(0,(hour-last)//timedelta(hours=1)-1) if last is not None else 0
            status,valid=observation(rule,quote,at,market_open=market_open,max_age=max_age)
            team,principal,_,key=params
            await db.execute('''INSERT INTO maple_syrup_watch.observation VALUES ($1,$2,$3,$4,$5,$6,$7)''',
                             team,principal,key,revision,hour,status,skipped)
            crossing=rule['crossing']
            if status=='match':
                price,observed,url=valid
                crossing+=1
                await db.execute('''INSERT INTO maple_syrup_watch.alert
                    (team,principal,rule_id,revision,crossing,channel,thread_ts,body,observed_at,source,state)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,'pending')''',team,principal,key,revision,crossing,
                    rule['channel'],rule['thread_ts'],alert_text(rule,price,observed,url),observed,url)
            armed=status=='nonmatch' if valid is not None else rule['armed']
            observed=valid[1] if valid is not None else rule['last_observed']
            await db.execute('''UPDATE maple_syrup_watch.rule SET last_hour=$5,last_observed=$6,armed=$7,crossing=$8
                WHERE team=$1 AND principal=$2 AND user_id=$3 AND id=$4''',*params,hour,observed,armed,crossing)
            return {'state':status,'skipped_hours':skipped,'crossing':crossing if status=='match' else None}

    async def pending(self,owner):
        async with self.pool.acquire() as db:
            rows=await db.fetch('''SELECT a.*,r.origin FROM maple_syrup_watch.alert a
                JOIN maple_syrup_watch.rule r
                ON r.team=a.team AND r.principal=a.principal AND r.id=a.rule_id
                WHERE a.team=$1 AND a.principal=$2 AND r.user_id=$3 AND a.state IN ('pending','unconfirmed')
                ORDER BY a.observed_at,a.crossing''',owner.team,owner.principal,owner.user_id)
        return [dict(row) for row in rows]

    async def reserve_delivery(self,owner,rule_id,*,revision,crossing):
        """Fence duplicates before a reviewed send. No receipt means an unresolved attempt."""
        params=owner.parameters(rule_id)
        async with self.pool.acquire() as db, db.transaction():
            rule=await self._locked_rule(db,params)
            if rule is None or rule['revision']!=revision or not rule['enabled'] or rule['removed']:
                return None
            team,principal,_,key=params
            row=await db.fetchrow('''UPDATE maple_syrup_watch.alert SET state='unconfirmed',attempts=attempts+1
                WHERE team=$1 AND principal=$2 AND rule_id=$3 AND revision=$4 AND crossing=$5
                AND state='pending' AND attempts<4 RETURNING *''',team,principal,key,revision,crossing)
            return dict(row) if row is not None else None

    async def defer_delivery(self,owner,rule_id,*,revision,crossing,attempt):
        """Release an admitted attempt only after the dispatcher proves no submission."""
        params=owner.parameters(rule_id)
        async with self.pool.acquire() as db, db.transaction():
            rule=await self._locked_rule(db,params)
            if rule is None:
                return
            team,principal,_,key=params
            active=rule['revision']==revision and rule['enabled'] and not rule['removed']
            await db.execute("""UPDATE maple_syrup_watch.alert SET state=$7,attempts=attempts-1
                WHERE team=$1 AND principal=$2 AND rule_id=$3 AND revision=$4 AND crossing=$5
                AND attempts=$6 AND state='unconfirmed'""",team,principal,key,revision,crossing,attempt,
                'pending' if active else 'superseded')

    async def settle_delivery(self,owner,rule_id,*,revision,crossing,attempt,receipt_id,outcome,
                              channel,thread_ts,body=None):
        """Record a verified Slack receipt, or a definite non-delivery from the gateway."""
        if outcome not in ('delivered','failed','denied') or not isinstance(receipt_id,str) or not receipt_id.strip():
            raise ValueError('A verified delivery outcome is required.')
        params=owner.parameters(rule_id)
        async with self.pool.acquire() as db, db.transaction():
            rule=await self._locked_rule(db,params)
            if rule is None:
                return None
            team,principal,_,key=params
            args=(team,principal,key,revision,crossing)
            alert=await db.fetchrow('''SELECT * FROM maple_syrup_watch.alert
                WHERE team=$1 AND principal=$2 AND rule_id=$3 AND revision=$4 AND crossing=$5''',*args)
            if (alert is None or alert['attempts']!=attempt or alert['channel']!=channel
                    or alert['thread_ts']!=thread_ts or outcome=='delivered' and body!=alert['body']):
                raise ValueError('The receipt does not match this attempt and destination.')
            if alert['state']!='unconfirmed':
                if alert['receipt_id']==receipt_id:
                    return alert['state']
                raise ValueError('This delivery attempt is no longer unresolved.')
            can_retry=(attempt<4 and rule['revision']==revision and rule['enabled'] and not rule['removed'])
            state='delivered' if outcome=='delivered' else 'pending' if outcome=='failed' and can_retry else 'failed'
            await db.execute('''UPDATE maple_syrup_watch.alert SET state=$6,receipt_id=$7
                WHERE team=$1 AND principal=$2 AND rule_id=$3 AND revision=$4 AND crossing=$5''',
                *args,state,receipt_id)
            return state
