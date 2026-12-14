"""Manage a price watch using the verified Slack request and approved module."""

import asyncio
import json
import os
from pathlib import Path
import re
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from maple.mediation import EffectNotApplied, Mediator
from maple.receipt_storage import ReceiptConflict
from maple.slack_ingress import extract
from maple.worker_transport import _close, _json, _peer_uid, _read, _write

from watch_store import Owner, amount, text_amount


MODULE = 'syrup-alerts'
TERMS = {'instrument', 'currency', 'comparison', 'threshold', 'zone'}
REQUEST_LIMIT = 4096
UNCONFIRMED = 'I could not confirm the price watch. Check your saved watches before trying again.'


def encode(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True).encode()


def normalize(value):
    if not isinstance(value, dict):
        raise ValueError('A price watch request is required.')
    source, action = value.get('source'), value.get('action')
    if not isinstance(source, str) or not re.fullmatch(r'u-[0-9]{4,19}', source):
        raise ValueError('Open your private Maple conversation to manage price watches.')
    fields = {'source', 'action'}
    if action in ('change', 'pause', 'resume', 'remove'):
        fields |= {'id', 'revision'}
        if (not isinstance(value.get('id'), str) or not re.fullmatch(r'[0-9a-f]{32}', value['id'])
                or type(value.get('revision')) is not int or not 0 < value['revision'] < 2**63):
            raise ValueError('Read the saved watch before changing it.')
    if action in ('create', 'change'):
        fields |= TERMS
        instrument, currency, comparison, threshold, zone = (value.get(key) for key in
            ('instrument', 'currency', 'comparison', 'threshold', 'zone'))
        if (not all(isinstance(item, str) for item in (instrument, currency, comparison, threshold, zone))
                or not re.fullmatch(r'[A-Z0-9]{4}:[A-Z0-9][A-Z0-9./-]{0,23}', instrument)
                or not re.fullmatch(r'[A-Z]{3}', currency) or comparison not in ('below', 'above')):
            raise ValueError('Use an exact listing, currency, and whether the price is above or below.')
        try:
            ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError('Use a recognized time zone.') from None
        value = {**value, 'threshold': text_amount(amount(threshold))}
    if action not in ('list', 'create', 'change', 'pause', 'resume', 'remove') or set(value) != fields:
        raise ValueError('Use one supported price watch action.')
    return value


def display(row):
    return {key: row[key] for key in ('instrument', 'currency', 'comparison', 'zone', 'revision', 'enabled')} | {
        'id': row['id'].hex, 'threshold': text_amount(row['threshold'])}


class WatchOperation:
    """Recheck authorization after review, immediately before using the store."""

    def __init__(self, control, value, authorization, request):
        self.control, self.value, self.authorization, self.request = control, value, authorization, request

    async def execute(self, material):
        if (material.bound.request != self.request or material.bound.principal != self.control.principal
                or material.native_session_id != self.authorization[3]):
            raise EffectNotApplied('The reviewed watch request was changed.')
        if await self.control.authorize(self.value['source']) != self.authorization:
            raise EffectNotApplied('The private request, session, or installed watch module changed.')
        try:
            return encode(await self.control.apply(self.value, self.authorization))
        except ValueError as error:
            raise EffectNotApplied(str(error)) from error


class WatchControl:
    """One user-scoped InkBox relay using the same store as the managed cron tick."""

    def __init__(self, store, revision, *, scope, ledger, worker, session, audit, checkbox):
        self.store, self.revision = store, revision
        self.scope, self.ledger, self.worker = scope, ledger, worker
        self.session, self.audit, self.checkbox = session, audit, checkbox
        self.principal, self.peer_uid = scope.principal, worker.peer_uid
        self.owner = Owner(scope.team_id, scope.principal, scope.user_id)

    async def authorize(self, source, *, wait_for_receipt=False):
        try:
            event_id = await self.scope.event_for_message_id(source)
            retained = await self.scope.retained_request(event_id)
            if wait_for_receipt:
                # A native tool can start just before its turn receipt is stored.
                for _ in range(8):
                    if retained['state'] != 'inflight':
                        break
                    await asyncio.sleep(.25)
                    retained = await self.scope.retained_request(event_id)
            bound_turns = await self.scope.source_turns(event_id, principal=self.principal)
        except ReceiptConflict:
            return None
        request = extract(retained['raw_frame'], team_id=self.scope.team_id, bot_id=self.scope.bot_id)
        if (retained['state'] != 'confirmed' or not bound_turns or request is None
                or request.event_id != event_id or request.command is not None
                or request.user_id != self.owner.user_id or not request.channel_id.startswith('D')):
            return None
        root = await self.scope.retained_thread_root(request.channel_id, request.thread_ts)
        if root is None:
            return None
        native = await self.ledger.review_session_for_reply([event_id])
        if not native or native != await self.session():
            return None
        profile = await self.worker.approved_modules('watch-control:'+uuid4().hex, expected_session=native)
        if profile is None or profile['modules'].get(MODULE) != self.revision:
            return None
        return event_id, request.channel_id, request.thread_ts, native

    async def apply(self, value, authorization):
        event_id, channel, thread, _ = authorization
        action = value['action']
        if action == 'create':
            terms = {key: value[key] for key in TERMS}
            identity = [self.owner.team, self.owner.user_id, event_id, terms]
            rule_id = uuid5(NAMESPACE_URL, 'maple:syrup-watch-rule:'+encode(identity).decode())
            saved = await self.store.configure(self.owner, rule_id, expected=None, channel=channel,
                                                thread_ts=thread, origin=value['source'], **terms)
            return {'status': 'saved', 'watch': display(saved)}

        rules = await self.store.list(self.owner)
        if action == 'list':
            return {'status': 'listed', 'watches': [display(row) for row in rules]}
        rule_id, revision = UUID(value['id']), value['revision']
        current = next((row for row in rules if row['id'] == rule_id), None)
        if action == 'remove':
            await self.store.remove(self.owner, rule_id, expected=revision)
            return {'status': 'removed'}
        if current is None:
            raise ValueError('The saved price watch is unavailable.')
        terms = {key: current[key] for key in TERMS}
        terms['threshold'] = text_amount(terms['threshold'])
        if action == 'change':
            terms.update({key: value[key] for key in TERMS})
        enabled = current['enabled'] if action == 'change' else action == 'resume'
        saved = await self.store.configure(self.owner, rule_id, expected=revision, enabled=enabled,
            channel=current['channel'], thread_ts=current['thread_ts'], origin=current['origin'], **terms)
        return {'status': 'saved', 'watch': display(saved)}

    async def run(self, raw):
        value = normalize(_json(raw))
        authorization = await self.authorize(value['source'], wait_for_receipt=True)
        if authorization is None:
            return {'status': 'unavailable', 'reason': 'Price watch setup is unavailable in this conversation.'}
        event_id, channel, thread, native = authorization
        request = encode({'operation': 'syrup_price_watch', 'revision': self.revision,
            'source_event_id': event_id, 'channel': channel, 'thread_ts': thread, 'watch': value})
        executor = WatchOperation(self, value, authorization, request)
        try:
            result = await Mediator(self.audit, self.checkbox, self.checkbox, executor,
                review_native_session_id=native).handle(principal=self.principal, request=request)
        except EffectNotApplied as error:
            return {'status': 'unavailable', 'reason': str(error)}
        if not result.decision:
            return {'status': 'unavailable', 'reason': result.reason}
        return _json(result.output)

    async def handle(self, reader, writer):
        try:
            if self.audit.failed:
                return
            if _peer_uid(writer) != self.peer_uid:
                await self.audit.record('syrup_watch_peer_refused', encode({'principal': self.principal}))
                return
            try:
                async with asyncio.timeout(90):
                    raw = await _read(reader, limit=REQUEST_LIMIT)
                    result = await self.run(raw)
            except ValueError as error:
                await self.audit.record('syrup_watch_invalid_request', encode({
                    'principal': self.principal, 'error': type(error).__name__}))
                result = {'status': 'unavailable', 'reason': 'The price watch request could not be verified.'}
            except Exception as error:
                if self.audit.failed:
                    return
                await self.audit.record('syrup_watch_control_unconfirmed', encode({
                    'principal': self.principal, 'error': type(error).__name__}))
                result = {'status': 'unconfirmed', 'reason': UNCONFIRMED}
            async with asyncio.timeout(5):
                await _write(writer, encode(result))
        except (OSError, TimeoutError):
            pass
        finally:
            await _close(writer)

    async def listen(self, path):
        path = Path(path)
        if not path.is_absolute() or '..' in path.parts or os.path.lexists(path):
            raise ValueError('A fresh absolute watch socket is required.')
        server = await asyncio.start_unix_server(self.handle, path=str(path))
        try:
            os.chmod(path, 0o600)
            return server
        except BaseException:
            server.close()
            await server.wait_closed()
            raise
