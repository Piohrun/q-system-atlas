#!/usr/bin/env python3
"""Stage original signed Fedora RPMs and install their pinned Tree-sitter executable without installing OS packages."""
import argparse
import ctypes
import gzip
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo


KEY = 'RPM-GPG-KEY-fedora-45-primary'
CLI = 'tree-sitter-cli-0.26.11-1.fc45.x86_64.rpm'
SOURCE = 'rust-tree-sitter-cli-0.26.11-1.fc45.src.rpm'
DIAGNOSTIC = 'rust-ansi_colours-1.2.3-5.fc45.src.rpm'
FINGERPRINT = '4f50a6114cd5c6976a7f1179655a4b02f577861e'
PINS = {
    CLI: (2541988, 'e3f8aa765d31b0bfd17dca0c35b7ba5da00c5a94156c4e682664056765a87509'),
    SOURCE: (213369, 'b38ad2c9a8b0368e072a833b4baaf7efea3e1903434ea76fd889dbbbcbf1ff0d'),
    DIAGNOSTIC: (43581, '0cc4b3c846d1f133b48f889b514299c2546f4d2a4c9d4403800830a008e58a8c'),
    KEY: (1672, '846912c73a910dab32da8ef0c0d68cb89d11ff514f598d2d1dd96d04d58b2425'),
    'GPL-3.0.txt': (35149, '3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986'),
}
ELF_SHA = '56651a68cdd1369add9cfe4e42653433bd349bc5ac68b38950fc7fdd6d421f52'
NOTICE_SHA = '3b99d8d1d105244cc5e56e4b4a4b9531fa391f966c1fbb7478d6afdd0afbf990'
DIAGNOSTIC_LICENSE_SHA = 'e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118'


def require(value, message):
    if not value:
        raise ValueError(message)


def verify(name, data):
    size, digest = PINS[name]
    require(len(data)==size and sha256(data).hexdigest()==digest, f'Wrong size or SHA-256 for {name}')


def unused(path):
    require(not path.exists() and not path.is_symlink(), 'Choose a new output path')
    path.parent.mkdir(parents=True, exist_ok=True)


def stage(inputs, destination):
    """Authenticate fixed local package bytes in a private RPM keyring, then enclose the originals unchanged."""
    unused(destination)
    with TemporaryDirectory(dir=destination.parent, prefix='.toolchain-stage-') as tmp:
        root = Path(tmp).resolve()
        db = root/'rpmdb'
        db.mkdir()
        members = {}
        for name in sorted(PINS):
            data = (inputs/name).read_bytes()
            verify(name, data)
            members[name] = data
            (root/name).write_bytes(data)
        env = dict(os.environ, LC_ALL='C', GNUPGHOME=str(root/'gnupg'))
        command = ['rpmkeys', '--dbpath', str(db), '--define', '_keyring rpmdb']
        subprocess.run([*command, '--import', root/KEY], check=True, env=env, capture_output=True)
        for name in (CLI, SOURCE, DIAGNOSTIC):
            result = subprocess.run([*command,'--checksig','--verbose',root/name], check=True, env=env,
                                    capture_output=True, text=True)
            # This recipe qualifies Fedora 45 RPM 6's long-fingerprint verdict.
            require(f'key fingerprint: {FINGERPRINT}: OK' in result.stdout and 'Payload SHA256 digest: OK' in result.stdout,
                    f'RPM did not confirm the pinned publisher signature and payload for {name}')
        output = root/'transfer.zip'
        with ZipFile(output,'x') as archive:
            for name,data in sorted(members.items()):
                info = ZipInfo(name, (2000,1,1,0,0,0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info,data,compress_type=ZIP_STORED)
        # Link is atomic and fails if another staging process published first.
        os.link(output,destination)


def platform_zstd(payload, expected):
    """Python versions without compression.zstd can use the Fedora platform compression library without a Python package."""
    lib = ctypes.CDLL('libzstd.so.1')
    decompress = lib.ZSTD_decompress
    decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
    decompress.restype = ctypes.c_size_t
    out = ctypes.create_string_buffer(expected)
    count = decompress(out,expected,payload,len(payload))
    require(count==expected,'Unexpected zstd output size')
    return out.raw


def rpm_payload(package, size, *, zstd=False):
    # Only called on a whole-file digest match to a single pinned Fedora RPM.
    pos = 96
    for i in range(2):
        require(package[pos:pos+4] == bytes.fromhex('8eade801'), 'Unexpected RPM header')
        indexes, strings = struct.unpack_from('>II',package,pos+8)
        pos += 16 + 16*indexes + strings
        if i==0:
            pos = (pos+7) & ~7
    data = package[pos:]
    if zstd:
        try:
            from compression import zstd as codec
        except ImportError:
            decoded = platform_zstd(data,size)
        else:
            decoded = codec.decompress(data)
    else:
        decoded = gzip.decompress(data)
    require(len(decoded)==size,'Unexpected RPM payload size')
    return decoded


def regular_files(payload, selected):
    """Read only the named regular files from the trusted newc payload, without extracting archive paths."""
    pos, result = 0, {}
    while pos < len(payload):
        header = payload[pos:pos+110]
        require(header[:6]==b'070701','Unexpected CPIO header')
        mode = int(header[14:22],16)
        size = int(header[54:62],16)
        name_size = int(header[94:102],16)
        start = pos+110
        name = payload[start:start+name_size-1].decode('utf-8').removeprefix('./')
        pos = (start+name_size+3) & ~3
        if name=='TRAILER!!!':
            break
        if name in selected:
            require(stat.S_ISREG(mode) and name not in result, 'Unexpected RPM member type or duplicate')
            result[name] = payload[pos:pos+size]
        pos = (pos+size+3) & ~3
    require(result.keys()==selected,'Missing expected RPM payload members')
    return result


def install(transfer, destination):
    unused(destination)
    with ZipFile(transfer) as archive:
        require(len(archive.infolist())==len(PINS) and set(archive.namelist())==set(PINS),'Unexpected staging archive contents')
        packages = {}
        for info in archive.infolist():
            require(info.file_size==PINS[info.filename][0],'Unexpected package length')
            data = archive.read(info)
            verify(info.filename, data)
            packages[info.filename] = data
    notices = 'usr/share/licenses/tree-sitter-cli/'
    vendor = regular_files(rpm_payload(packages[CLI],7439064,zstd=True),
                           {'usr/bin/tree-sitter', notices+'LICENSE', notices+'LICENSE.dependencies'})
    crate, = regular_files(rpm_payload(packages[DIAGNOSTIC],29944),{'ansi_colours-1.2.3.crate'}).values()
    with tarfile.open(fileobj=BytesIO(crate),mode='r:gz') as obj:
        diagnostic_license = obj.extractfile('ansi_colours-1.2.3/LICENSE').read()
    output = {'bin/tree-sitter':vendor['usr/bin/tree-sitter'], 'notices/tree-sitter-MIT.txt':vendor[notices+'LICENSE'],
              'notices/Fedora-dependencies.txt':vendor[notices+'LICENSE.dependencies'], 'notices/GPL-3.0.txt':packages['GPL-3.0.txt'],
              'notices/ansi_colours-LGPL-3.0.txt':diagnostic_license}
    require(sha256(output['bin/tree-sitter']).hexdigest()==ELF_SHA, 'Unexpected executable')
    require(sha256(output['notices/Fedora-dependencies.txt']).hexdigest()==NOTICE_SHA, 'Unexpected dependency notice')
    require(sha256(diagnostic_license).hexdigest()==DIAGNOSTIC_LICENSE_SHA,'Unexpected diagnostic library license')
    receipt = dict(platform='Fedora 45 x86_64', publisher_key_fingerprint=FINGERPRINT,
                   supplier_packages={name:PINS[name][1] for name in PINS},
                   installed_sha256={name:sha256(raw).hexdigest() for name,raw in output.items()})
    with TemporaryDirectory(dir=destination.parent,prefix='.toolchain-install-') as tmp:
        root = Path(tmp)/'install'
        for name,raw in output.items():
            path = root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
            path.chmod(0o755 if name=='bin/tree-sitter' else 0o644)
        version = subprocess.check_output([root/'bin/tree-sitter','--version'],text=True).strip()
        require(version=='tree-sitter 0.26.11','Staged CLI reported an unexpected version')
        receipt['version'] = version
        (root/'receipt.json').write_text(json.dumps(receipt,sort_keys=True,indent=2)+'\n',encoding='utf-8')
        unused(destination)
        root.rename(destination)
    return receipt


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action',required=True)
    prep = sub.add_parser('stage',help='Verify signed local RPM inputs using Fedora RPM 6 and package the originals.')
    prep.add_argument('--inputs',required=True,type=Path)
    workstation = sub.add_parser('install',help='Install the pinned user-local CLI and notices using Python alone.')
    workstation.add_argument('--transfer',required=True,type=Path)
    for cmd in (prep,workstation):
        cmd.add_argument('--out',required=True,type=Path)
    args = cli.parse_args()
    try:
        if args.action=='stage':
            stage(args.inputs,args.out)
        else:
            receipt=install(args.transfer,args.out)
            print(receipt['version'])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cli.exit(1,str(exc)+'\n')
