"""Run inside the minimal test root. The current directory is the only writable workspace."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from zipfile import ZipFile


BASE = 'fe89fc4a9be8d5645ffc9748b4f00205bcaac6fc'
HEAD = 'c98a5c14ee47cd466b0fb08b11633e851c5cc11f'
ABSENT = ['cc','gcc','clang','rustc','cargo','q','node','rpm','rpmkeys','unzip','tree-sitter']


def run(*args, checked=True):
    p = subprocess.run(args,capture_output=True,timeout=90)
    if checked and p.returncode:
        raise RuntimeError(f'{args[0]} {args[1]} exited {p.returncode}: '+p.stderr.decode()[-500:])
    return p


def main(mode):
    work=Path('/work')
    if os.getuid()==0 or [name for _,name in socket.if_nameindex()]!=['lo']:
        raise ValueError('Qualification requires an unprivileged UID and isolated network')
    if any(shutil.which(name) for name in ABSENT):
        raise ValueError('Unexpected host executable in the analyst root')
    for name in ('source','parser'):
        with ZipFile('/inputs/'+name+'.zip') as archive:
            archive.extractall(work if name=='source' else work/'parser')
    atlas = work/'q-system-atlas/qatlas'
    atlas.chmod(0o755)
    os.environ['QATLAS_PARSER_DIR'] = '/work/parser'
    index = [atlas,'index','--repo','/repo','--project','public-kx','--store','/work/observations.sqlite',
             '--ref',BASE,'--ref',HEAD,'--cache','/work/parse.sqlite']
    missing = run(*index,checked=False)
    if missing.returncode==0 or b'tree-sitter' not in missing.stderr:
        raise ValueError('Expected a missing-CLI error on the fresh image')
    if mode=='staged':
        run(sys.executable,'/work/q-system-atlas/tools/toolchain_stage.py','install',
            '--transfer','/inputs/toolchain.zip','--out','/work/kit')
        os.environ['PATH']='/work/kit/bin:/usr/bin'
    else:
        os.environ['PATH']='/reference:/usr/bin'
    products={}
    for role,cmd in (
        ('index',index),
        ('evidence',[atlas,'evidence','f','--revision',HEAD,'--project','public-kx','--store','/work/observations.sqlite','--format','json']),
        ('lineage',[atlas,'lineage','--repo','/repo','--ref',HEAD,'`:daily/','--format','json']),
        ('review',[atlas,'review','--repo','/repo','--base',BASE,'--head',HEAD,'--format','json']),
        ('review_warm',[atlas,'review','--repo','/repo','--base',BASE,'--head',HEAD,'--format','json','--cache','/work/parse.sqlite'])):
        data=run(*cmd).stdout
        (work/(role+'.result')).write_bytes(data)
        products[role]=sha256(data).hexdigest()
    decision = json.loads((work/'review.result').read_bytes())
    if not decision['changed_files'] or products['review']!=products['review_warm']:
        raise ValueError('Review failed to identify the source change or differs on the index cache')
    locations = json.loads((work/'lineage.result').read_bytes())
    if not any(s['path']=='taq/daily.q' and s['operation']=='upsert' for s in locations['file_sites']):
        raise ValueError('Public source sentinel missing')
    if b'taq/daily.q' not in (work/'evidence.result').read_bytes():
        raise ValueError('Indexed definition query failed to return its public path')
    print(json.dumps(dict(base=BASE,head=HEAD,products=products,revision=decision['head'],
                          changed_files=decision['changed_files'],rule_sha256=decision['analyzer']['rules_sha256'],
                          analyst_uid_nonzero=True,network_interfaces=['lo'],initially_absent=ABSENT,
                          missing_cli_failed=True,cli_version=run('tree-sitter','--version').stdout.decode().strip(),
                          git=run('git','--version').stdout.decode().strip(),python=sys.version.split()[0]),sort_keys=True))


if __name__=='__main__':
    main(sys.argv[1])
