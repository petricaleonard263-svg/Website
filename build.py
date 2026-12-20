import pathlib,hashlib,json,base64,zlib
root=pathlib.Path(__file__).parent
files={}
for p in sorted((root/'payload').rglob('*')):
 if p.is_file() and '__pycache__' not in p.parts:
  b=p.read_bytes(); files[p.relative_to(root/'payload').as_posix()]=hashlib.sha256(b).hexdigest()
(root/'manifest.json').write_text(json.dumps({'files':files},indent=2)+'\n')
