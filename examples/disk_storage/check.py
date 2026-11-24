"""Measure fixed q file operations in disposable directories and independently reopen their results."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
SOURCE = HERE / 'sites.q'
TIMED = HERE / 'timed.q'
MARK = 'ATLAS-STORAGE '
RUN = '.probe.run:{[s] @[ {v:value x;`status`qtype`value!(`ok;type v;v)};s;{`status`error!(`error;x)}]};'


def invoke(binary, cwd, expressions, *, definitions=False, timed=False):
    code = [SOURCE.read_text() if definitions else '', TIMED.read_text() if timed else '', RUN]
    for expr in expressions:
        code.append('-1 "' + MARK + '",.j.j .probe.run[' + json.dumps(expr) + '];')
    code.append('exit 0')
    p = subprocess.run([binary, '-q'], cwd=cwd, input='\n'.join(code)+'\n', capture_output=True,
                       text=True, timeout=20)
    if p.returncode:
        raise ValueError(f'Native q exited {p.returncode}. Check executable and license availability before running the fixture.')
    rows = [json.loads(s[len(MARK):]) for s in p.stdout.splitlines() if s.startswith(MARK)]
    if p.stderr.strip() or len(rows) != len(expressions):
        raise ValueError('Native fixture did not report every expression: ' + p.stderr[:220])
    return dict(zip(expressions, rows))


def files(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file()}


def expect(raw, typ, value):
    if raw != dict(status='ok', qtype=typ, value=value):
        raise ValueError(f'Unexpected q return {raw!r}, expected q type {typ} and value {value!r}')


def table(values):
    return [{'v':v} for v in values]


def capture(binary):
    with TemporaryDirectory(prefix='atlas-storage-') as wd:
        home = Path(wd)
        primary, other = home/'primary', home/'other'
        primary.mkdir()
        other.mkdir()
        writer = invoke(binary, primary, ['.disk.'+n+'[]' for n in ('flat','splay','append','insert','appendTree','insertTree','named')]
                        + ['.disk.byValue[.disk.mem]', '.disk.mem', '.disk.vector[]', '.disk.extendVector[]', '.disk.insertVector[]',
                           '.disk.scalar[]', '.disk.raw[]', '.disk.rawBytes[]', '.disk.create[]', '.disk.computed[`chosen;73]'], definitions=True)
        for fn, val in [('flat',':book'),('splay',':tree/'),('append',':book'),('appendTree',':tree/'),('named','.disk.mem'),
                        ('vector',':numbers'),('extendVector',':numbers'),('scalar',':setting'),('raw',':note.txt'),
                        ('rawBytes',':bytes'),('create',':newbook')]:
            expect(writer['.disk.'+fn+'[]'], -11, val)
        for fn, idx in [('insert',3),('insertTree',3),('insertVector',3)]:
            expect(writer['.disk.'+fn+'[]'], 7, [idx])
        expect(writer['.disk.byValue[.disk.mem]'], 98, table([2,4,6,8]))
        expect(writer['.disk.mem'], 98, table([2,4,6]))
        expect(writer['.disk.computed[`chosen;73]'], -11, ':chosen')
        before = files(primary)
        rejected = invoke(binary, primary, ['.disk.bad[]','.disk.keyed[]','.disk.unsafeSymbols[]','.disk.absent[]',
                                           '.disk.directUpdate[]','.disk.directDelete[]','.disk.functionalUpdate[]'], definitions=True)
        for expr, result in rejected.items():
            expected = {'.disk.directUpdate[]':'length', '.disk.directDelete[]':':tree', '.disk.functionalUpdate[]':'length'}
            accepted_error = ('missing' in result.get('error','') if expr == '.disk.absent[]'
                              else result.get('error') == expected.get(expr,'type'))
            if result.get('status') != 'error' or not accepted_error:
                raise ValueError(f'Unexpected rejection {expr} {result!r}')
        after = files(primary)
        if before != after or set(after) != {'book','tree/.d','tree/v','numbers','setting','note.txt','bytes','newbook','chosen'}:
            raise ValueError('Unexpected on-disk files or rejected write changed their bytes')
        # Independent q process, without the writer definitions or in-memory table.
        reader = invoke(binary, primary, ['get `:book','value `:tree','get `:tree/','get `:numbers','get `:setting','get `:chosen',
                        'get `:newbook','read0 `:note.txt','read1 `:note.txt','read1 `:bytes','get `:note.txt','get `.disk.mem'])
        for expr in ('get `:book','value `:tree','get `:tree/'):
            expect(reader[expr],98,table([2,4,6,9]))
        expect(reader['get `:newbook'],98,table([7]))
        expect(reader['get `:numbers'],7,[2,4,6,9])
        expect(reader['get `:setting'],-7,41)
        expect(reader['get `:chosen'],-7,73)
        expect(reader['read0 `:note.txt'],0,['abc','def'])
        expect(reader['read1 `:note.txt'],4,[f'{v:02x}' for v in b'abc\ndef\n'])
        expect(reader['read1 `:bytes'],4,['01','02','ff'])
        if any(reader[expr]['status']!='error' for expr in ('get `:note.txt','get `.disk.mem')):
            raise ValueError('Raw text or absent in-memory binding unexpectedly read as a q object')
        queries = invoke(binary,primary,['.disk.query[]','.disk.prices[]','.disk.functional[]','.disk.queryGet[]'], definitions=True)
        for expr, answer in queries.items():
            if expr == '.disk.prices[]':
                expect(answer,7,[2,4,6,9])
            else:
                expect(answer,98,table([2,4,6,9]))
        other_write = invoke(binary,other,['get `:book','`:book set 123'])
        other_read = invoke(binary,other,['get `:book'])
        expect(other_read['get `:book'],-7,123)
        if other_write['get `:book']['status']!='error' or files(primary)!=after:
            raise ValueError('Relative file names did not isolate the two current directories')
        timed_dir = home/'timed'
        timed_dir.mkdir()
        invoke(binary,timed_dir,['n'],timed=True)
        timed_reader = invoke(binary,timed_dir,['get `:daily','get `:unused'])
        expect(timed_reader['get `:daily'],98,table([7,7]))
        if set(files(timed_dir)) != {'daily/.d','daily/v'} or timed_reader['get `:unused']['status'] != 'error':
            raise ValueError('Timed-expression repeat count disagrees with persisted state')
        version = invoke(binary,other,['.z.K','string .z.k','.z.o'])
    return dict(schema_version=1, source_sha256=sha256(SOURCE.read_bytes()).hexdigest(),
                timed_source_sha256=sha256(TIMED.read_bytes()).hexdigest(), fresh_timed_reader=timed_reader,
                runtime={name:version[exp]['value'] for name,exp in [('version','.z.K'),('release','string .z.k'),('platform','.z.o')]},
                writer=writer, fresh_reader=reader, fresh_query_reader=queries, rejected=rejected, persisted_file_sha256=after,
                rejected_writes_preserved_all_bytes=True, other_working_directory=dict(writer=other_write,fresh_reader=other_read))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--q',default='q',help='Installed native q executable')
    args=parser.parse_args()
    binary=shutil.which(args.q)
    if not binary:
        parser.error('Native q is required for this experiment')
    print(json.dumps(capture(str(Path(binary).absolute())),indent=2,sort_keys=True))
