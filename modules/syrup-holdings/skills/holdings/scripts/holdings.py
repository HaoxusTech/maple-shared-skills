"""Read and commit one private holding sheet from the Maple Sandbox."""

import argparse
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


PRIVATE_REPOSITORY=Path('/home/maple/syrup/holdings.git')
REF='refs/heads/main'
FILENAME='holdings.json'
SCHEMA='holdings/v1'
MAX_DOCUMENT=512*1024
SHA=re.compile(r'[0-9a-f]{40}\Z')
GIT_ENV={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LANG':'C.UTF-8',
         'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null',
         'GIT_NO_REPLACE_OBJECTS':'1','GIT_TERMINAL_PROMPT':'0',
         'GIT_AUTHOR_NAME':'Maple-Syrup','GIT_AUTHOR_EMAIL':'syrup@maple.invalid',
         'GIT_COMMITTER_NAME':'Maple-Syrup','GIT_COMMITTER_EMAIL':'syrup@maple.invalid'}


class HoldingsError(ValueError):
    pass


class HoldingsConflict(HoldingsError):
    pass


def unique_fields(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise HoldingsError('The holdings document contains a repeated field.')
        result[key]=value
    return result


def decode(raw):
    if len(raw)>MAX_DOCUMENT:
        raise HoldingsError('The holdings document exceeds the size limit.')
    try:
        return json.loads(raw,object_pairs_hook=unique_fields)
    except (ValueError,RecursionError) as error:
        if isinstance(error,HoldingsError): raise
        raise HoldingsError('Provide a valid JSON holdings document.') from None


def positive_decimal(value, *, limit=None):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,30}(?:\.[0-9]{1,20})?',value):
        raise HoldingsError('Write holding sizes as decimal strings.')
    number=Decimal(value)
    if number<=0 or limit is not None and number>limit:
        raise HoldingsError('Holding sizes must be positive and weights cannot exceed 100 percent.')
    text=format(number,'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def canonicalize(document):
    if (not isinstance(document,dict) or set(document)!={'schema','holdings'}
            or document['schema']!=SCHEMA or not isinstance(document['holdings'],list)):
        raise HoldingsError('Provide a holdings/v1 document with a holdings array.')
    allowed={'instrument_id','company','exchange','symbol','currency','as_of','units','weight_percent'}
    rows=[]
    known_ids=set()
    for entry in document['holdings']:
        if (not isinstance(entry,dict) or set(entry)-allowed or not {'company','symbol'} & set(entry)
                or any(not isinstance(value,str) or not value.strip() for value in entry.values())):
            raise HoldingsError('Each holding needs a company or symbol. All supplied fields must be nonempty strings.')
        row=dict(entry)
        if 'as_of' in row:
            try:
                if date.fromisoformat(row['as_of']).isoformat()!=row['as_of']:
                    raise ValueError()
            except ValueError:
                raise HoldingsError('Use a valid as-of date in YYYY-MM-DD form.') from None
        if 'units' in row:
            row['units']=positive_decimal(row['units'])
        if 'weight_percent' in row:
            row['weight_percent']=positive_decimal(row['weight_percent'],limit=100)
        if 'exchange' in row and 'symbol' in row:
            listing=f"{row['exchange']}:{row['symbol']}"
            if row.setdefault('instrument_id',listing)!=listing:
                raise HoldingsError('The instrument identifier differs from the supplied exchange and symbol.')
        if 'instrument_id' in row:
            if row['instrument_id'] in known_ids:
                raise HoldingsError('The holdings document contains a repeated instrument identifier.')
            known_ids.add(row['instrument_id'])
        rows.append(row)
    return {'schema':SCHEMA,'holdings':rows}


def git(repository,*args,input_bytes=None,allowed=(0,)):
    command=['/usr/bin/git','--no-replace-objects','-c','core.hooksPath=/dev/null']
    if repository is not None: command+=['--git-dir',str(repository)]
    try:
        result=subprocess.run([*command,*args],input=input_bytes,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,env=GIT_ENV,umask=0o077,timeout=20)
    except (OSError,subprocess.SubprocessError):
        raise HoldingsError('The private Git operation could not be confirmed.') from None
    if result.returncode not in allowed:
        raise HoldingsError('The private Git operation could not be confirmed.')
    return result


def private_directory(path, *, create=False):
    if create:
        path.mkdir(mode=0o700,exist_ok=True)
    info=path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid()
            or info.st_mode&0o077 or path.resolve(strict=True)!=path):
        raise HoldingsError('The holdings repository needs a private, owner-only directory.')


def private_repository(repository):
    private_directory(repository)
    for directory in ('objects','refs','refs/heads'):
        private_directory(repository/directory)
    alternates=repository/'objects/info/alternates'
    if alternates.exists() or alternates.is_symlink():
        raise HoldingsError('The private holdings repository cannot use a shared Git object store.')


def initialize(repository):
    private_directory(repository.parent,create=True)
    if not repository.exists():
        with tempfile.TemporaryDirectory(prefix='.holdings-init-',dir=repository.parent) as temporary:
            source=Path(temporary)/'repository'
            source.mkdir(mode=0o700)
            git(None,'init','--bare','--initial-branch=main','--object-format=sha1','--template=',str(source))
            try:
                source.rename(repository)
            except OSError:
                # An identical initialization can win the race.
                if not repository.is_dir(): raise
    private_repository(repository)


def read_holdings(repository):
    empty={'schema':SCHEMA,'holdings':[]}
    if not repository.parent.exists(): return None,empty
    private_directory(repository.parent)
    if not repository.exists(): return None,empty
    private_repository(repository)
    if git(repository,'show-ref','--verify','--quiet',REF,allowed=(0,1)).returncode==1:
        return None,empty
    revision=git(repository,'rev-parse','--verify',REF+'^{commit}').stdout.decode('ascii').strip()
    if not SHA.fullmatch(revision):
        raise HoldingsError('The current private revision is invalid.')
    return revision,read_revision(repository,revision)


def read_revision(repository,revision):
    raw=git(repository,'show',revision+':'+FILENAME).stdout
    return canonicalize(decode(raw))


def save_holdings(repository, document, *, expected_revision, request_id):
    if expected_revision is not None and not SHA.fullmatch(expected_revision):
        raise HoldingsError('Read the current private revision before saving.')
    if not re.fullmatch(r'u-[0-9]{4,32}',request_id):
        raise HoldingsError('A Maple request identifier is required.')
    updated=canonicalize(document)
    revision,current=read_holdings(repository)
    if updated==current:
        return revision,current,False
    if revision!=expected_revision:
        raise HoldingsConflict('Your holdings changed before this save. Read the latest version before editing.')
    raw=(json.dumps(updated,indent=2,ensure_ascii=True)+'\n').encode('ascii')
    if len(raw)>MAX_DOCUMENT:
        raise HoldingsError('The holdings document exceeds the size limit.')
    initialize(repository)
    blob=git(repository,'hash-object','-w','--stdin',input_bytes=raw).stdout.strip()
    tree=git(repository,'mktree',input_bytes=b'100644 blob '+blob+b'\t'+FILENAME.encode()+b'\n').stdout.strip()
    parent=['-p',revision] if revision else []
    commit=git(repository,'commit-tree',tree.decode('ascii'),*parent,
               '-m','Update private holdings','-m','Maple request '+request_id).stdout.decode('ascii').strip()
    if not SHA.fullmatch(commit) or read_revision(repository,commit)!=updated:
        raise HoldingsError('The staged holdings could not be read back.')
    try:
        git(repository,'update-ref',REF,commit,revision or '0'*40)
    except HoldingsError:
        latest,observed=read_holdings(repository)
        if observed==updated:
            return latest,observed,False
        if latest!=revision:
            raise HoldingsConflict('Your holdings changed before this save. Read the latest version before editing.') from None
        raise
    return commit,read_revision(repository,commit),True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='operation',required=True)
    commands.add_parser('read',help='Read the private holdings document and its Git revision')
    save=commands.add_parser('save',help='Commit a holdings document supplied on standard input')
    save.add_argument('--expected',required=True,help='Current Git revision or none')
    save.add_argument('--request-id',required=True)
    args=parser.parse_args()
    try:
        if args.operation=='read':
            revision,document=read_holdings(PRIVATE_REPOSITORY)
            outcome={'revision':revision,'document':document}
        else:
            expected=None if args.expected=='none' else args.expected
            document=decode(sys.stdin.buffer.read(MAX_DOCUMENT+1))
            revision,document,changed=save_holdings(PRIVATE_REPOSITORY,document,
                expected_revision=expected,request_id=args.request_id)
            outcome={'revision':revision,'document':document,'changed':changed}
    except (HoldingsError,OSError) as error:
        message=str(error) if isinstance(error,HoldingsError) else 'The private holdings operation was unavailable.'
        parser.exit(1,message+'\n')
    print(json.dumps(outcome,separators=(',',':')))


if __name__=='__main__':
    main()
