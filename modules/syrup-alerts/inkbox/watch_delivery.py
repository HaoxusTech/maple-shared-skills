"""Evaluate the installed price-watch module and reconcile its managed Slack receipts."""

import asyncio
from collections import Counter
from uuid import NAMESPACE_URL, uuid5

from maple.managed_schedules import Definition, Owner as ScheduleOwner, utc
from maple.postgres_config import postgres_dsn
from maple.postgres_permissions import require_transaction_role
from maple.trusted_secret import read_secret

from watch_control import MODULE, WatchControl
from watch_store import Owner as WatchOwner, WatchStore


DEFERRED = frozenset(('worker_busy','worker_unavailable','origin_unavailable','module_unavailable','deferred'))


def notice_id(owner, alert):
    # A quote may cross a threshold again after re-arming, and edited rules
    # start a fresh revision. Neither may reuse an earlier Slack notice.
    parts=(owner.team_id,owner.user_id,alert['rule_id'],alert['revision'],alert['crossing'])
    return uuid5(NAMESPACE_URL,'maple:syrup-watch:'+':'.join(map(str,parts)))


class PriceWatch:
    """Composition point for the authorized quote reader and the existing cron tick."""

    def __init__(self,store,router,occurrences,read_quote,*,revision,max_age):
        self.store=store
        self.router=router
        self.occurrences=occurrences
        self.read_quote=read_quote
        self.revision=revision
        self.max_age=max_age
        self.lock=asyncio.Lock()

    def bind_user(self, **trusted):
        return WatchControl(self.store, self.revision, **trusted)

    async def tick_schedules(self,observed_at):
        if self.lock.locked():
            return {'syrup-watch-busy':1}
        async with self.lock:
            counts=Counter()
            for row in await self.store.scheduled_owners(self.router.team_id):
                owner=ScheduleOwner(row['principal'],row['team'],row['user_id'])
                counts.update(await self.tick(owner,observed_at))
            return {'syrup-watch-'+name:count for name,count in counts.items()}

    async def tick(self,owner,observed_at):
        """Run one owner check using InkBox's clock and retained Slack scope."""
        now=utc(observed_at)
        hour=now.replace(minute=0,second=0,microsecond=0)
        watch_owner=WatchOwner(owner.team_id,owner.principal,owner.user_id)
        results=Counter()
        # Receipt lookup is harmless after disablement and can recognize a
        # post that had already been admitted while the module was active.
        pending=await self.store.pending(watch_owner)
        for alert in pending:
            if alert['state']=='unconfirmed':
                state=await self._reconcile(owner,watch_owner,alert)
                if state is not None:
                    results[state]+=1
        due=[rule for rule in await self.store.list(watch_owner)
             if rule['enabled'] and (rule['last_hour'] is None or rule['last_hour']<hour)]
        if not due and not any(alert['state']=='pending' for alert in pending):
            return dict(results)
        pins=await self.router.managed_schedule_pins(owner)
        if pins.get(MODULE)!=self.revision:
            results['module_unavailable']+=1
            return dict(results)
        prices={}
        for rule in due:
            instrument=(rule['instrument'],rule['currency'])
            if instrument not in prices:
                try:
                    prices[instrument]=await self.read_quote(*instrument,now)
                except (OSError,TimeoutError):
                    prices[instrument]=(None,True)
            quote,market_open=prices[instrument]
            result=await self.store.check(watch_owner,rule['id'],revision=rule['revision'],checked_at=now,
                                          quote=quote,market_open=market_open,max_age=self.max_age)
            results[result['state']]+=1
        for alert in await self.store.pending(watch_owner):
            if alert['state']=='pending':
                results[await self._dispatch(owner,watch_owner,alert,now)]+=1
        return dict(results)

    async def _dispatch(self,owner,watch_owner,alert,now):
        destination=alert['channel'],alert['thread_ts']
        origin=await self.router.managed_schedule_origin(owner,*destination)
        if origin is None:
            return 'origin_unavailable'
        key=notice_id(owner,alert)
        definition=Definition('syrup-watch-'+key.hex,self.revision,'hourly')
        attempt=await self.store.reserve_delivery(watch_owner,alert['rule_id'],revision=alert['revision'],
                                                  crossing=alert['crossing'])
        if attempt is None:
            return 'alert_unavailable'
        message={'origin':origin,'level':'WARNING','context':'Price watch matched.',
                 'output':attempt['body'],'notification':'exact'}
        outcome=await self.router.dispatch_schedule(owner,definition,message,self.occurrences,observed_at=now,
                                                    module=MODULE,destination=destination,notice_id=key)
        if outcome in DEFERRED:
            await self.store.defer_delivery(watch_owner,alert['rule_id'],revision=alert['revision'],
                                            crossing=alert['crossing'],attempt=attempt['attempts'])
        return outcome

    async def _reconcile(self,owner,watch_owner,alert):
        receipt=await self.router.managed_schedule_receipt(owner,notice_id(owner,alert),alert['channel'],
                                                          alert['thread_ts'])
        if receipt is None:
            return None
        payload=receipt['payload']
        if (payload.get('channel'),payload.get('thread_ts'),payload.get('text'))!=(
                alert['channel'],alert['thread_ts'],alert['body']):
            return 'receipt_mismatch'
        if receipt.get('state')=='denied':
            outcome,receipt_id='denied',receipt['job_id']
        else:
            result=receipt['result']
            if result.get('thread')!='confirmed' or result.get('fidelity')!='exact':
                return 'receipt_mismatch'
            outcome,receipt_id='delivered',result['request_id']
        return await self.store.settle_delivery(watch_owner,alert['rule_id'],revision=alert['revision'],
                                                crossing=alert['crossing'],attempt=alert['attempts'],
                                                receipt_id=receipt_id,outcome=outcome,channel=alert['channel'],
                                                thread_ts=alert['thread_ts'],body=alert['body'])


def make_managed_job(*,database_secret,read_quote,revision,max_age,allow_insecure_loopback_fixture=False):
    """Opt an InkBox deployment into the separately installed watch module."""
    async def build(stack,router,occurrences):
        import asyncpg

        async def check(connection):
            await require_transaction_role(connection,schema='maple_syrup_watch',
                tables={'rule','observation','alert'},
                updates={'rule':{'revision','instrument','currency','comparison','threshold','channel','thread_ts',
                                 'zone','enabled','removed','armed','last_observed','last_hour','crossing'},
                         'alert':{'state','attempts','receipt_id'}},
                deletes=set(),sequences=set())

        dsn=postgres_dsn(read_secret(database_secret),allow_insecure_loopback_fixture=allow_insecure_loopback_fixture)
        pool=await asyncpg.create_pool(dsn,min_size=1,max_size=4,timeout=10,command_timeout=15,init=check)
        stack.push_async_callback(pool.close)
        return PriceWatch(WatchStore(pool),router,occurrences,read_quote,revision=revision,max_age=max_age)
    return build
