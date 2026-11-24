"""Compare a privately staged Fedora CLI with the reference CLI in two fresh empty Linux roots."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory


HERE=Path(__file__).resolve().parent


def root_mounts():
    stdlib=Path(sysconfig.get_path('stdlib'))
    # Bind individual platform libraries. No host /usr/bin, home, RPM database, compiler toolset or Cargo registry is mounted.
    tools={name: Path(shutil.which(name)).resolve() for name in ('git','env','python3')}
    mounts=['--symlink','usr/lib64','/lib64','--dir','/usr/bin','--ro-bind',str(stdlib),str(stdlib),
            '--tmpfs',str(stdlib/'site-packages')]
    binaries=[*tools.values(),*sorted(Path(sysconfig.get_config_var('DESTSHARED')).glob('*.so'))]
    # The staged executable additionally needs Fedora's libgcc runtime.
    binaries.append(Path(shutil.which('tree-sitter')).resolve())
    libs={}
    for path in binaries:
        out=subprocess.check_output(['ldd',path],text=True)
        for name in re.findall(r'(/[^\s]+) \(0x',out):
            lib=Path(name)
            libs['/usr/lib64/'+lib.name]=lib.resolve()
    for name,path in sorted(libs.items()):
        mounts.extend(['--ro-bind',str(path),name])
    for name,path in sorted(tools.items()):
        mounts.extend(['--ro-bind',str(path),'/usr/bin/'+name])
    return mounts


def qualify(release,transfer,repo):
    manifest=json.loads((release/'manifest.json').read_bytes())
    mounts=root_mounts()
    for name,path in [('source.zip',release/'source.zip'),('parser.zip',release/'parser.zip'),('toolchain.zip',transfer)]:
        mounts.extend(['--ro-bind',str(path.resolve()),'/inputs/'+name])
    for name in ('source.zip','parser.zip'):
        if sha256((release/name).read_bytes()).hexdigest()!=manifest['artifacts'][name]['sha256']:
            raise ValueError(name+' differs from the release manifest')
    with TemporaryDirectory(prefix='qatlas-analyst-roots-') as td:
        passwd=Path(td)/'passwd'
        passwd.write_text(f'analyst:x:{os.getuid()}:{os.getgid()}:Analyst:/work:/bin/false\n')
        results={}
        for mode in ('reference','staged'):
            work=Path(td)/mode
            work.mkdir()
            reference=['--ro-bind',shutil.which('tree-sitter'),'/reference/tree-sitter'] if mode=='reference' else []
            cmd=['bwrap','--unshare-all','--die-with-parent','--new-session','--clearenv','--tmpfs','/',
                 '--proc','/proc','--dev','/dev','--tmpfs','/tmp','--dir','/inputs','--dir','/etc',
                 '--ro-bind',str(passwd),'/etc/passwd',*mounts,*reference,
                 '--ro-bind',str(repo.resolve()),'/repo','--ro-bind',str(HERE/'analyst.py'),'/qualify.py',
                 '--bind',str(work),'/work','--chdir','/work','--setenv','PATH','/usr/bin',
                 '--setenv','LC_ALL','C','--setenv','PYTHONDONTWRITEBYTECODE','1','--setenv','GIT_CONFIG_NOSYSTEM','1',
                 '--','/usr/bin/python3','/qualify.py',mode]
            p=subprocess.run(cmd,capture_output=True,text=True,timeout=300)
            if p.returncode:
                raise ValueError(f'Isolated {mode} root failed: '+p.stderr[-700:])
            results[mode]=json.loads(p.stdout)
        if results['reference']!=results['staged']:
            raise ValueError('Provisioned and reference observations differ')
        for name in results['reference']['products']:
            if (Path(td)/'reference'/(name+'.result')).read_bytes()!=(Path(td)/'staged'/(name+'.result')).read_bytes():
                raise ValueError(name+' output bytes differ')
    return dict(schema_version=1,atlas_revision=manifest['revision'],atlas_source_sha256=manifest['artifacts']['source.zip']['sha256'],
                parser_archive_sha256=manifest['artifacts']['parser.zip']['sha256'],transfer_sha256=sha256(transfer.read_bytes()).hexdigest(),
                results=results['staged'],comparison='all five standard command outputs matched byte for byte')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    for arg in ('release','transfer','repo'):
        cli.add_argument('--'+arg,required=True,type=Path)
    args=cli.parse_args()
    print(json.dumps(qualify(args.release,args.transfer,args.repo),sort_keys=True,indent=2))
