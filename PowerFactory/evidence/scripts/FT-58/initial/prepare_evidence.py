"""Offline PRIVATE-to-review archive preparation; never auto-publish or enable support."""
import argparse
import hashlib
import io
import json
from pathlib import Path,PurePosixPath
import re
import zipfile


def sha(raw):return hashlib.sha256(raw).hexdigest()


def checked_archive(raw,record):
    if sha(raw)!=record.get('configured_scripts_zip_sha256'):raise ValueError('Exact configured ZIP hash mismatch')
    z=zipfile.ZipFile(io.BytesIO(raw))
    names=z.namelist()
    if len(set(names))!=len(names) or len(names)>300:raise ValueError('Unexpected ZIP inventory')
    for n in names:
        p=PurePosixPath(n)
        if p.is_absolute() or '..' in p.parts or '\\' in n or ':' in n:raise ValueError('Unsafe ZIP path')
    hashes=record.get('script_sha256')
    if not isinstance(hashes,dict) or not hashes:raise ValueError('Missing per-file runtime hashes')
    for n,h in hashes.items():
        if n not in names or sha(z.read(n))!=h:raise ValueError('Exact runtime hash mismatch: '+n)
    return {n:z.read(n) for n in names if not n.endswith('/')}


def redactor(texts):
    tokens=set()
    for text in texts:
        tokens.update(re.findall(r'(?<![A-Za-z0-9_])([A-Za-z0-9_.-]+)\.IntUser',text))
        tokens.update(re.findall(r'(?:Users|Studenten)[/\\]+([^/\\\r\n\"<>]+)',text))
        tokens.update(re.findall(r'\\{2,}([A-Za-z0-9_.-]+)\\+EES\\',text))
    tokens={t for t in tokens if t and t not in ('<user>','<lab-host>')}
    def clean(text):
        for token in sorted(tokens,key=len,reverse=True):text=text.replace(token,'<redacted>')
        return text.replace('\r\n','\n')
    return clean


def prepare(result,scripts,console,target):
    raw=Path(result).read_bytes();record=json.loads(raw.decode('utf-8-sig'))
    runtime=checked_archive(Path(scripts).read_bytes(),record)
    # Preserve failures as failures. Successful completion is not validation.
    if record.get('defaults_changed') is not False or record.get('creator_support_changed') is not False:
        raise ValueError('Support/default disclosure missing; review manually')
    entries={'result.json':raw,'console.txt':Path(console).read_bytes()}
    entries.update({'configured_scripts/'+n:v for n,v in runtime.items()})
    decoded={n:v.decode('utf-8-sig') for n,v in entries.items()}
    clean=redactor(decoded.values())
    target=Path(target)
    if target.exists():raise ValueError('Fresh review directory required; never overwrite')
    target.mkdir(parents=True)
    files=[]
    for n,original in entries.items():
        value=clean(decoded[n]).encode('utf-8')
        p=target/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value)
        files.append(dict(path=n,original_sha256=sha(original),archived_sha256=sha(value),
            archived_lf_normalized_sha256=sha(value.replace(b'\r\n',b'\n')),
            disclosure='Text identifiers redacted and CRLF normalized to LF; original raw bytes retained separately on Lab PC'))
    provenance=dict(publication_ready=False,manual_privacy_review_required=True,files=files,
        complete_console_claimed=False,warning_disclosure='Preserve all captured warnings; manually disclose capture gaps.',
        configured_raw_zip_sha256=record['configured_scripts_zip_sha256'],
        result_flags={k:record.get(k) for k in ('success','diagnostic_completed','validation_passed','error','restored','cleanup_ok')},
        support_changed=False,defaults_changed=False,
        source_hash_disclosure='Result/runtime script hashes refer to original Lab bytes, not redacted archived scripts; both reconciled per-file here.')
    (target/'provenance.json').write_text(json.dumps(provenance,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    (target/'test_archive_integrity.py').write_text(
        "import hashlib,json,unittest\nfrom pathlib import Path\nROOT=Path(__file__).resolve().parent\n"
        "class Integrity(unittest.TestCase):\n"
        "    def test_hashes(self):\n"
        "        p=json.loads((ROOT/'provenance.json').read_text(encoding='utf-8'))\n"
        "        self.assertFalse(p['publication_ready'] or p['support_changed'] or p['defaults_changed'])\n"
        "        for f in p['files']:\n"
        "            raw=(ROOT/f['path']).read_bytes().replace(b'\\r\\n',b'\\n')\n"
        "            self.assertEqual(hashlib.sha256(raw).hexdigest(),f['archived_lf_normalized_sha256'])\n"
        "if __name__=='__main__':unittest.main()\n",encoding='utf-8')
    return target


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('result','scripts','console','target'):p.add_argument('--'+n,required=True)
    a=p.parse_args();print(prepare(a.result,a.scripts,a.console,a.target))
