"""Create a private Syrup report from aligned market and portfolio evidence."""

import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

from move_calc import ESTIMATED_UNITS, assess, as_time, estimated_weights, weight_change
from report_html import html_report


HOME=Path('/home/maple')
SCHEMA='syrup-move-report/v1'
MAX_INPUT=8*1024*1024


def move_evidence(report, amended_holdings=()):
    rows=[{key:value for key,value in row.items() if key!='retrieved_at'}
          for row in report['results'] if row['status']=='material'
          or (row['status']=='within_threshold' and row['instrument_id'] in amended_holdings)]
    return {'moves':rows,'risk':report['risk']} if rows else {'moves':[]}


def projection(data, *, replay, reporting_currency=None, fx=None):
    revision=data['holdings_revision']
    if not isinstance(revision,str) or not re.fullmatch(r'[0-9a-f]{40}',revision):
        raise ValueError('A saved holdings revision is required.')
    cutoff=as_time(data['cutoff'])
    local_day=cutoff.astimezone(ZoneInfo(data['zone'])).date().isoformat()
    held=data['holdings']
    if not isinstance(held,dict) or held.get('schema')!='holdings/v1' or not isinstance(held.get('holdings'),list):
        raise ValueError('A holdings/v1 document is required.')
    currency={}
    for row in held['holdings']:
        instrument=row['instrument_id']
        if (not isinstance(instrument,str) or not re.fullmatch(r'[A-Z0-9]{4}:[A-Z0-9][A-Z0-9./-]{0,23}',instrument)
                or instrument in currency or not re.fullmatch(r'[A-Z]{3}',row['currency'])):
            raise ValueError('Every holding needs one exact listing and currency.')
        currency[instrument]=row['currency']
    observations=data['observations']
    if not isinstance(observations,dict) or set(observations)-set(currency):
        raise ValueError('Observations must belong to the selected holdings revision.')
    results=[]
    for key in sorted(currency):
        try:
            row=assess(key,currency[key],observations.get(key),cutoff)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
            row={'instrument_id':key,'currency':currency[key],'status':'incomplete',
                 'reason':'An observation failed the source, calendar, or cutoff checks.'}
        results.append(row)
    try:
        valuation=data.get('valuation')
        if valuation or replay:
            risk=weight_change(valuation,currency,cutoff)
        else:
            risk=estimated_weights(held['holdings'],results,cutoff,date.fromisoformat(local_day),
                                   reporting_currency=reporting_currency,fx=fx)
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
        risk={'status':'unavailable','reason':'Portfolio valuations could not be verified.'}
    report={'schema':SCHEMA,'mode':'historical_replay' if replay else 'completed_session',
            'synthetic':replay and data.get('synthetic') is True,
            'local_date':local_day,'cutoff':cutoff.isoformat(),'zone':data['zone'],
            'holdings_revision':revision,'threshold_pct':'5','results':results,'risk':risk,
            'delivery_candidate':None}
    evidence=move_evidence(report)
    if evidence['moves'] and not replay:
        payload=json.dumps(evidence,sort_keys=True,ensure_ascii=True).encode()
        report['delivery_candidate']={
            'sessions':[[row['instrument_id'],row['session']] for row in evidence['moves']],
            'evidence_sha256':hashlib.sha256(payload).hexdigest()}
    return report


def plain_summary(result):
    material=[row for row in result['results'] if row['status']=='material']
    unavailable=sum(row['status']=='incomplete' for row in result['results'])
    if material:
        highlights=[]
        for row in material[:5]:
            symbol=row['instrument_id'].split(':',1)[1]
            move=float(row['move_pct'])
            change=f'{move:+.2f}%' if abs(round(move,2))>5 else ('up over 5%' if move>0 else 'down over 5%')
            highlights.append(f'{symbol} {change}')
        highlights=', '.join(highlights)
        text=f"{len(material)} holding{'s' if len(material)!=1 else ''} moved more than 5%. {highlights}."
    elif not result['results']:
        text='There are no holdings to check.'
    elif all(row['status']=='closed' for row in result['results']):
        text='There is no new completed trading session to report.'
    elif unavailable==len(result['results']):
        text='Market data was unavailable for this check.'
    else:
        text='The completed checks found no moves over 5%.'
    if unavailable and unavailable!=len(result['results']):
        text+=f' Data was incomplete for {unavailable} holdings.'
    if material and result['risk'].get('basis')==ESTIMATED_UNITS and result['risk']['status']=='observed':
        text+=' The report includes estimated allocation changes.'
    if result['mode']=='historical_replay':
        return 'Historical replay. '+text
    if result.get('amends'):
        return 'Updated 08:00 report. '+text
    return text


def private_dir(path):
    path.mkdir(mode=0o700,exist_ok=True)
    entry=path.lstat()
    if (not stat.S_ISDIR(entry.st_mode) or entry.st_uid!=os.geteuid()
            or entry.st_mode&0o077 or path.resolve(strict=True)!=path):
        raise ValueError('Use an owner-only directory for portfolio reports.')


def private_holdings():
    repository=HOME/'syrup'/'holdings.git'
    def git(*args):
        return subprocess.check_output(
            ['/usr/bin/git','--no-replace-objects','--git-dir',str(repository),*args],
            env={'HOME':'/nonexistent','PATH':'/usr/bin:/bin','LANG':'C.UTF-8','GIT_CONFIG_NOSYSTEM':'1',
                 'GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null','GIT_NO_REPLACE_OBJECTS':'1'},
            stderr=subprocess.DEVNULL,timeout=20)
    revision=git('rev-parse','--verify','refs/heads/main^{commit}').decode('ascii').strip()
    if not re.fullmatch(r'[0-9a-f]{40}',revision):
        raise ValueError('The private holdings revision could not be verified.')
    return revision,json.loads(git('show',revision+':holdings.json'))


def report_name(result,raw):
    if result.get('amends'):
        identity={'amends':result['amends'],
                  'evidence':move_evidence(result,result['amended_holdings'])}
        raw=json.dumps(identity,sort_keys=True,ensure_ascii=True).encode()
    day=date.fromisoformat(result['local_date']).isoformat()
    return day+'-'+hashlib.sha256(raw).hexdigest()[:16]


def read_report(directory,name):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}-[0-9a-f]{16}',name):
        raise ValueError('Choose an existing private move report.')
    private_dir(directory)
    path=directory/name
    if not path.is_dir():
        raise ValueError('The specified private report is missing.')
    private_dir(path)
    if not (path/'report.html').is_file() or (path/'report.html').is_symlink():
        raise ValueError('The saved report file is unavailable.')
    descriptor=os.open(path/'report.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(descriptor,'rb') as stream:
        entry=os.fstat(stream.fileno())
        if not stat.S_ISREG(entry.st_mode) or entry.st_uid!=os.geteuid():
            raise ValueError('Use a private report owned by the current user.')
        raw=stream.read(MAX_INPUT+1)
    if len(raw)>MAX_INPUT:
        raise ValueError('The saved report data is too large.')
    result=json.loads(raw)
    if result['schema']!=SCHEMA or report_name(result,raw)!=name:
        raise ValueError('The saved report did not match its recorded identity.')
    return result


def write_report(directory,result):
    private_dir(directory)
    raw=(json.dumps(result,sort_keys=True,ensure_ascii=True,indent=2)+'\n').encode()
    path=directory/report_name(result,raw)
    if path.exists():
        read_report(directory,path.name)
        return path,False
    temporary=Path(tempfile.mkdtemp(prefix='.moves-',dir=directory))
    try:
        for filename,text in (('report.json',raw.decode()),('report.html',html_report(result,plain_summary(result)))):
            with (temporary/filename).open('x',encoding='utf-8') as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
        if result['mode']=='completed_session' and private_holdings()[0]!=result['holdings_revision']:
            raise ValueError('The saved holdings changed before the report could be published.')
        try:
            temporary.rename(path)
        except OSError:
            if not path.exists():
                raise
            read_report(directory,path.name)
            return path,False
        return path,True
    finally:
        if temporary.exists(): shutil.rmtree(temporary)


def recheck_report(directory,original_name,original,current):
    """Save a quiet amendment only when verified evidence changes a reported outcome."""
    tracked=set(original.get('amended_holdings',()))
    tracked.update(row['instrument_id'] for row in original['results'] if row['status']=='material')
    previous=move_evidence(original,tracked)
    latest=move_evidence(current,tracked)
    current_holdings={row['instrument_id']:row for row in current['results']}
    for row in previous['moves']:
        observed=current_holdings.get(row['instrument_id'])
        if observed is not None and (observed['status'] not in ('material','within_threshold')
                                     or observed['session']!=row['session']):
            return directory/original_name,'unconfirmed',current
    if previous==latest:
        return directory/original_name,'unchanged',current
    amendment={**current,'amends':original_name,'delivery_candidate':None,
               'amended_holdings':sorted(row['instrument_id'] for row in latest['moves'])}
    path,created=write_report(directory,amendment)
    return path,'updated' if created else 'unchanged',amendment


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replay',type=Path,help='Write a labeled replay to the given private directory')
    args=parser.parse_args()
    try:
        raw=sys.stdin.buffer.read(MAX_INPUT+1)
        if len(raw)>MAX_INPUT:
            raise ValueError('The move report input exceeds its size limit.')
        data=json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError('A move report input document is required.')
        if args.replay is None:
            revision,holdings=private_holdings()
            if data.get('holdings_revision')!=revision:
                raise ValueError('Refresh market evidence for the current holdings revision.')
            data['holdings']=holdings
            directory=HOME/'syrup'/'moves'
        else:
            directory=args.replay.absolute()
        report=projection(data,replay=args.replay is not None)
        path,_=write_report(directory,report)
    except (ValueError,KeyError,TypeError,AttributeError,OSError,subprocess.SubprocessError) as error:
        parser.exit(1,(str(error) if type(error) is ValueError else 'The private move report could not be confirmed.')+'\n')
    print(json.dumps({'preview':plain_summary(report),'report_json':str(path/'report.json'),
                      'report_html':str(path/'report.html')},separators=(',',':')))


if __name__=='__main__':
    main()
