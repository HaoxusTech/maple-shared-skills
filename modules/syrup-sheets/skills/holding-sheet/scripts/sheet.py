"""Publish a private holding sheet from authorized, sourced market observations."""

import argparse
from contextlib import contextmanager
from datetime import date
import fcntl
import html
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from market_rows import news_windows, normalize_metric, timestamp


HOME=Path('/home/maple')
MAX_INPUT=2*1024*1024
METRICS={'price':'Price','pe':'Trailing P/E','market_cap':'Market cap'}
REF='refs/heads/main'
SHA=re.compile(r'[0-9a-f]{40}\Z')


def private(path, *, create=False):
    if create:
        path.mkdir(mode=0o700,exist_ok=True)
    info=path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid()
            or info.st_mode&0o077 or path.resolve(strict=True)!=path):
        raise ValueError('The holding sheet needs private, owner-only storage.')


def holdings_git(*args):
    repository=HOME/'syrup'/'holdings.git'
    private(repository)
    return subprocess.check_output(
        ['/usr/bin/git','--no-replace-objects','--git-dir',str(repository),*args],
        env={'HOME':'/nonexistent','PATH':'/usr/bin:/bin','LANG':'C.UTF-8','GIT_CONFIG_NOSYSTEM':'1',
             'GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null','GIT_NO_REPLACE_OBJECTS':'1'},
        stderr=subprocess.DEVNULL,timeout=20)


def current_revision():
    return holdings_git('rev-parse','--verify',REF+'^{commit}').decode('ascii').strip()


def holdings_at(revision):
    data=json.loads(holdings_git('show',revision+':holdings.json'))
    if not isinstance(data,dict) or data.get('schema')!='holdings/v1' or not isinstance(data.get('holdings'),list):
        raise ValueError('The saved holdings document is unavailable.')
    # Market collection and the sheet only require the public instrument identities.
    identities={}
    for row in data['holdings']:
        instrument=row['instrument_id']
        if (not re.fullmatch(r'[A-Z0-9]{4}:[A-Z0-9][A-Z0-9./-]{0,23}',instrument)
                or not re.fullmatch(r'[A-Z]{3}',row['currency']) or instrument in identities):
            raise ValueError('The saved holdings contain an invalid listing.')
        identities[instrument]=row['currency']
    return identities


@contextmanager
def locked_directory():
    base=HOME/'syrup'
    private(base,create=True)
    root=base/'sheets'
    private(root,create=True)
    fd=os.open(root/'.refresh.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield root
    finally:
        os.close(fd)


def snapshots(root):
    if not root.exists(): return []
    private(root)
    dates=[]
    for item in root.iterdir():
        if re.fullmatch(r'\d{4}-\d\d-\d\d',item.name):
            private(item)
            dates.append(item)
    return sorted(dates)


def snapshot_rows(identities, observations, previous, *, cutoff, local_zone):
    if not isinstance(observations,dict) or set(observations)-set(identities):
        raise ValueError('Market observations must match the exact held listings.')
    old={row['instrument_id']:row for row in previous['holdings']} if previous is not None else {}
    rows=[]
    for instrument,currency in sorted(identities.items()):
        data=observations.get(instrument,{})
        if not isinstance(data,dict) or set(data)-{*METRICS,'headlines','coverage'}:
            raise ValueError('Unexpected fields in the instrument observations.')
        prior=old.get(instrument,{})
        metrics={}
        for kind in METRICS:
            metric=normalize_metric(data.get(kind),cutoff=cutoff,currency=currency,kind=kind)
            previous_metric=prior.get('metrics',{}).get(kind,{})
            if prior.get('currency')==currency and previous_metric.get('status') in ('observed','stale'):
                if (metric['status'] in ('observed','stale')
                        and timestamp(previous_metric['as_of'])>timestamp(metric['as_of'])):
                    metric={**previous_metric,'status':'stale','reason':'The source returned an older observation.'}
                elif metric['status']=='unavailable':
                    metric={**previous_metric,'status':'stale','reason':metric['reason']}
            metrics[kind]=metric
        windows=news_windows(data.get('headlines',[]),data.get('coverage'),cutoff=cutoff,local_zone=local_zone)
        rows.append({'instrument_id':instrument,'currency':currency,'metrics':metrics,'news':windows})
    return rows


def plain(text):
    return html.escape(' '.join(text.split())).replace('|','&#124;').replace('[','&#91;').replace(']','&#93;')


def markdown(payload):
    text=[f"# Holding sheet for {payload['local_date']}","",f"Market cutoff {payload['cutoff']}",'']
    for row in payload['holdings']:
        text.extend([f"## {row['instrument_id']} ({row['currency']})",'',
                     '| Metric | Value | Observed | Basis and source |','| --- | --- | --- | --- |'])
        for kind,label in METRICS.items():
            value=row['metrics'][kind]
            status=value['status']
            if status in ('unavailable','not_applicable'):
                text.append(f"| {label} | {status.replace('_',' ')} |  | {plain(value['reason'])} |")
                continue
            stale=' (previous observation)' if status=='stale' else ''
            detail=' '+plain(value['reason']) if status=='stale' and value.get('reason') else ''
            basis=value['basis'].replace('_',' ')
            source=f"[Source](<{value['source']}>)"
            text.append(f"| {label} | {value['value']} {value['unit']}{stale} | {value['as_of']} | {basis}, {source}.{detail} |")
        for label,window in row['news'].items():
            coverage='Coverage incomplete.' if window['coverage']=='partial' else 'Source coverage confirmed.'
            text.extend(['',f'### Last {label}','',coverage,''])
            if not window['stories']:
                text.append('No stories in the available evidence.')
            for story in window['stories']:
                summary=plain(story['summary']) if story['summary'] else 'Summary unavailable.'
                text.append(f"- {story['published_at'][:10]} · {plain(story['title'])}. {summary} [Source](<{story['source']}>)")
        text.append('')
    if not payload['holdings']:
        text.append('No holdings have been saved.')
    return '\n'.join(text)+'\n'


def write_file(path, content):
    with path.open('x',encoding='utf-8') as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(*, revision, cutoff, local_zone, observations):
    if not isinstance(revision,str) or not SHA.fullmatch(revision):
        raise ValueError('The saved holdings revision is required.')
    day=cutoff.astimezone(local_zone).date().isoformat()
    with locked_directory() as root:
        existing=snapshots(root)
        if current_revision()!=revision:
            raise ValueError('The holdings changed before refresh. Collect the current listings.')
        identities=holdings_at(revision)
        target=root/day
        if existing and existing[-1]>target:
            raise ValueError('A newer sheet is already published.')
        if target.exists():
            current=json.loads((target/'snapshot.json').read_text())
            if (current['holdings_revision'],current['cutoff'],current['zone'])==(revision,cutoff.isoformat(),local_zone.key):
                return current
            raise ValueError('A different sheet has already been published for this local date.')
        previous=json.loads((existing[-1]/'snapshot.json').read_text()) if existing else None
        rows=snapshot_rows(identities,observations,previous,cutoff=cutoff,local_zone=local_zone)
        payload={'schema':'holding-sheet/v1','local_date':day,'zone':local_zone.key,'cutoff':cutoff.isoformat(),
                 'holdings_revision':revision,'holdings':rows}
        staging=Path(tempfile.mkdtemp(prefix='.sheet-',dir=root))
        try:
            write_file(staging/'snapshot.json',json.dumps(payload,ensure_ascii=True,indent=2)+'\n')
            write_file(staging/'sheet.md',markdown(payload))
            sync_directory(staging)
            if current_revision()!=revision:
                raise ValueError('The holdings changed before publication.')
            staging.rename(target)
            sync_directory(root)
            return json.loads((target/'snapshot.json').read_text())
        finally:
            if staging.exists(): shutil.rmtree(staging)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='operation',required=True)
    refresh=commands.add_parser('publish')
    refresh.add_argument('--revision',required=True)
    refresh.add_argument('--cutoff',required=True)
    refresh.add_argument('--zone',required=True)
    show=commands.add_parser('show')
    show.add_argument('--day',type=date.fromisoformat)
    show.add_argument('--format',choices=('json','markdown'),default='markdown')
    args=parser.parse_args()
    try:
        if args.operation=='publish':
            raw=sys.stdin.buffer.read(MAX_INPUT+1)
            if len(raw)>MAX_INPUT:
                raise ValueError('The holding sheet input exceeds its size limit.')
            result=publish(revision=args.revision,cutoff=timestamp(args.cutoff),
                           local_zone=ZoneInfo(args.zone),observations=json.loads(raw))
            print(json.dumps({'local_date':result['local_date'],'holdings':len(result['holdings'])}))
        else:
            root=HOME/'syrup'/'sheets'
            available=snapshots(root)
            selected=[item for item in available if args.day is None or item.name==args.day.isoformat()]
            if not selected: raise ValueError('No holding sheet is available for that date.')
            filename='snapshot.json' if args.format=='json' else 'sheet.md'
            print((selected[-1]/filename).read_text(),end='')
    except (OSError,ValueError,TypeError,KeyError,ZoneInfoNotFoundError,subprocess.SubprocessError) as error:
        message=str(error) if type(error) is ValueError else 'The private holding sheet could not be confirmed.'
        parser.exit(1,message+'\n')


if __name__=='__main__':
    main()
