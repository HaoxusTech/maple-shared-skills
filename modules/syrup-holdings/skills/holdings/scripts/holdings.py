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
SEC_LISTINGS_URL = 'https://www.sec.gov/files/company_tickers_exchange.json'
COMPANY_SUFFIXES = {'co', 'company', 'corp', 'corporation', 'inc', 'incorporated', 'llc', 'ltd', 'limited', 'plc'}
# ISO 10383 operating market identifiers for the supported exchange names.
EXCHANGE_NAMES = {
    'nasdaq': 'XNAS',
    'new york stock exchange': 'XNYS',
    'nyse': 'XNYS',
}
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


def market_id(exchange):
    return EXCHANGE_NAMES.get(' '.join(exchange.casefold().split()), exchange)


def canonicalize(document):
    if (not isinstance(document,dict) or set(document)!={'schema','holdings'}
            or document['schema']!=SCHEMA or not isinstance(document['holdings'],list)):
        raise HoldingsError('Provide a holdings/v1 document with a holdings array.')
    result={}
    required={'exchange','symbol','currency','as_of'}
    allowed=required | {'instrument_id','units','weight_percent'}
    for entry in document['holdings']:
        if (not isinstance(entry,dict) or not required.issubset(entry) or set(entry)-allowed
                or not all(isinstance(entry[key],str) for key in required)):
            raise HoldingsError('Each holding needs an exchange, symbol, currency and as-of date.')
        exchange,symbol,currency,as_of=(entry[key] for key in ('exchange','symbol','currency','as_of'))
        if 'instrument_id' not in entry:
            exchange = market_id(exchange)
        if (not re.fullmatch(r'[A-Z0-9]{4}',exchange)
                or not re.fullmatch(r'[A-Z0-9][A-Z0-9./-]{0,23}',symbol)
                or not re.fullmatch(r'[A-Z]{3}',currency)):
            raise HoldingsError('Use the exact exchange, listed symbol and currency.')
        try:
            if date.fromisoformat(as_of).isoformat()!=as_of: raise ValueError()
        except ValueError:
            raise HoldingsError('Use a valid as-of date in YYYY-MM-DD form.') from None
        instrument=exchange+':'+symbol
        if entry.get('instrument_id',instrument)!=instrument or instrument in result:
            raise HoldingsError('Use each identified listing only once.')
        row={'instrument_id':instrument,'exchange':exchange,'symbol':symbol,'currency':currency,'as_of':as_of}
        if 'units' in entry: row['units']=positive_decimal(entry['units'])
        if 'weight_percent' in entry:
            row['weight_percent']=positive_decimal(entry['weight_percent'],limit=100)
        result[instrument]=row
    return {'schema':SCHEMA,'holdings':[result[key] for key in sorted(result)]}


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
               '-m','Update private holdings','-m','Maple-Request: '+request_id).stdout.decode('ascii').strip()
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


def set_size(repository, instrument, size, *, request_id):
    """Correct a single known listing without replacing the portfolio."""
    revision, document = read_holdings(repository)
    holding = next((row for row in document['holdings']
                    if row['instrument_id'] == instrument), None)
    if holding is None:
        raise HoldingsError('That exact listing is not in your saved holdings.')
    holding.update(size)
    return save_holdings(repository, document, expected_revision=revision, request_id=request_id)


def add_holdings(repository, holdings, *, request_id):
    """Add the identified holdings from one request in one Git update."""
    revision, document = read_holdings(repository)
    positions = {row['instrument_id']: row for row in document['holdings']}
    for holding in holdings:
        candidate = {'as_of': date.today().isoformat(), **holding}
        row = canonicalize({'schema': SCHEMA, 'holdings': [candidate]})['holdings'][0]
        existing = positions.get(row['instrument_id'])
        if existing is None:
            positions[row['instrument_id']] = row
        elif any(existing.get(key) != row[key] for key in holding):
            raise HoldingsError('That listing is already saved with different details. Read it before making a correction.')
    document['holdings'] = list(positions.values())
    return save_holdings(repository, document, expected_revision=revision, request_id=request_id)


def company_key(name):
    words = re.findall(r'[^\W_]+', name.casefold())
    while words and words[-1] in COMPANY_SUFFIXES:
        words.pop()
    return tuple(words)


def sec_listings():
    try:
        response = subprocess.run(
            ['maple-web', 'fetch', SEC_LISTINGS_URL], capture_output=True, check=True, timeout=25,
        )
        catalog = json.loads(response.stdout)
        fields = ('cik', 'name', 'ticker', 'exchange')
        if set(catalog['fields']) != set(fields) or len(catalog['fields']) != len(fields):
            raise ValueError('Unexpected SEC listing fields')
        rows = [dict(zip(catalog['fields'], row, strict=True)) for row in catalog['data']]
        if any(not isinstance(row['name'], str) or not isinstance(row['ticker'], str)
               or row['exchange'] is not None and not isinstance(row['exchange'], str) for row in rows):
            raise ValueError('Invalid SEC listing')
        return rows
    except (AttributeError, KeyError, OSError, subprocess.SubprocessError, TypeError, ValueError):
        raise HoldingsError('The public listing lookup was unavailable. Ask the user which listing they own.') from None


def company_listings(name, catalog):
    """Resolve an issuer name or initials verified by its listed ticker."""
    key = company_key(name)
    if not key:
        raise HoldingsError('Provide the company name to look up.')
    issuers = {row['cik'] for row in catalog if company_key(row['name']) == key}
    if not issuers and len(key) == 1:
        initials = key[0]
        # A ticker alone can belong to an unrelated issuer. Require its verified name to agree.
        issuers = {row['cik'] for row in catalog if row['ticker'].casefold() == initials
                   and ''.join(word[0] for word in company_key(row['name'])) == initials}
    pairs = {(row['ticker'], row['exchange']) for row in catalog if row['cik'] in issuers}
    return [{'symbol': ticker, 'exchange': exchange}
            for ticker, exchange in sorted(pairs, key=lambda pair: (pair[0], pair[1] or ''))]


def listing_options(company, candidates, catalog):
    options = {'field': 'listing', 'company': company, 'candidates': candidates}
    if candidates:
        return options
    query = company.strip().casefold()
    matches = sorted(
        {(row['name'], row['ticker'], row['exchange']) for row in catalog
         if row['exchange'] and query in row['name'].casefold()}
    )
    options['possible_matches'] = [
        {'issuer': issuer, 'symbol': ticker, 'exchange': exchange}
        for issuer, ticker, exchange in matches[:8]
    ]
    options['more_matches'] = len(matches) > 8
    return options


def record_holdings(repository, positions, *, request_id):
    """Resolve the user's investment descriptions before making any Git update."""
    if not isinstance(positions, list) or not positions:
        raise HoldingsError('Provide the holdings from the request as a nonempty JSON array.')
    allowed = {'company', 'symbol', 'exchange', 'currency', 'units', 'weight_percent', 'as_of'}
    holdings = []
    questions = []
    catalog = None
    for position in positions:
        if (not isinstance(position, dict) or set(position)-allowed
                or not {'company', 'symbol'} & set(position)
                or not all(isinstance(value, str) and value.strip() for value in position.values())):
            raise HoldingsError('Provide either a company name or the stated ticker for each holding.')
        holding = dict(position)
        company = holding.pop('company', None)
        if company is not None:
            if catalog is None:
                catalog = sec_listings()
            candidates = company_listings(company, catalog)
            matching = [item for item in candidates if item['exchange'] is not None]
            if 'exchange' in holding:
                expected_market = market_id(holding['exchange'])
                matching = [item for item in matching if market_id(item['exchange']) == expected_market]
            proposed_symbol = holding.get('symbol')
            if proposed_symbol is not None:
                matching = [item for item in matching if item['symbol'] == proposed_symbol.upper()]
            if len(matching) != 1 or (proposed_symbol is None and 'exchange' not in holding
                                      and len(candidates) != 1):
                questions.append(listing_options(company, candidates, catalog))
                continue
            holding.update(matching[0])
        if 'exchange' not in holding:
            if catalog is None:
                catalog = sec_listings()
            symbol = holding['symbol'].upper()
            exchanges = sorted({row['exchange'] for row in catalog
                                if row['ticker'] == symbol and row['exchange']})
            if len(exchanges) != 1:
                questions.append({'field': 'exchange', 'symbol': symbol,
                                  'candidates': [{'symbol': symbol, 'exchange': exchange}
                                                 for exchange in exchanges]})
                continue
            holding['exchange'] = exchanges[0]
        if 'currency' not in holding:
            exchange = market_id(holding['exchange'])
            if exchange not in EXCHANGE_NAMES.values():
                questions.append({'field': 'currency', 'symbol': holding['symbol']})
                continue
            holding['currency'] = 'USD'
        holdings.append(holding)
    if questions:
        return {'needs_clarification': questions}
    revision, document, changed = add_holdings(repository, holdings, request_id=request_id)
    return {'revision': revision, 'document': document, 'changed': changed}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='operation',required=True)
    commands.add_parser('read')
    lookup = commands.add_parser('lookup-company', help='Look up a company’s listings without saving a holding')
    lookup.add_argument('name')
    record = commands.add_parser('record', help='Record all holdings from one request')
    record.add_argument('--request-id', required=True)
    record.add_argument('positions_json', nargs='?', default='-', help='One JSON array, or - to read standard input')
    save=commands.add_parser('save')
    save.add_argument('--expected',required=True)
    save.add_argument('--request-id',required=True)
    update=commands.add_parser('set-size', help='Correct the size of one saved listing')
    update.add_argument('instrument', help='Exact saved listing, for example XNAS:EXAMPLE')
    size=update.add_mutually_exclusive_group(required=True)
    size.add_argument('--units')
    size.add_argument('--weight-percent')
    update.add_argument('--request-id',required=True)
    args=parser.parse_args()
    try:
        if args.operation == 'lookup-company':
            catalog = sec_listings()
            listings = company_listings(args.name, catalog)
            outcome = {'source': SEC_LISTINGS_URL, 'listings': listings}
            if not listings:
                options = listing_options(args.name, listings, catalog)
                outcome.update(possible_matches=options['possible_matches'], more_matches=options['more_matches'])
        elif args.operation == 'record':
            positions = (sys.stdin.buffer.read(MAX_DOCUMENT+1)
                         if args.positions_json == '-' else args.positions_json.encode('utf-8'))
            outcome = record_holdings(PRIVATE_REPOSITORY, decode(positions), request_id=args.request_id)
        elif args.operation=='read':
            revision,document=read_holdings(PRIVATE_REPOSITORY)
            outcome={'revision':revision,'document':document}
        elif args.operation == 'set-size':
            size = {}
            if args.units is not None:
                size['units'] = args.units
            if args.weight_percent is not None:
                size['weight_percent'] = args.weight_percent
            revision, document, changed = set_size(PRIVATE_REPOSITORY, args.instrument, size,
                                                   request_id=args.request_id)
            outcome={'revision':revision,'document':document,'changed':changed}
        else:
            expected=None if args.expected=='none' else args.expected
            revision,document,changed=save_holdings(PRIVATE_REPOSITORY,
                decode(sys.stdin.buffer.read(MAX_DOCUMENT+1)),expected_revision=expected,request_id=args.request_id)
            outcome={'revision':revision,'document':document,'changed':changed}
    except (HoldingsError,OSError) as error:
        message=str(error) if isinstance(error,HoldingsError) else 'The private holdings operation was unavailable.'
        parser.exit(1,message+'\n')
    print(json.dumps(outcome,separators=(',',':')))


if __name__=='__main__':
    main()
