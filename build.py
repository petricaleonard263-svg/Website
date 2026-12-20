import pathlib,hashlib,json
root=pathlib.Path(__file__).parent
excluded={'manifest.json','bootstrap.py','build.py','README.md'}
files={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*')) if p.is_file() and p.name not in excluded and not any(x.startswith('.') or x=='__pycache__' for x in p.relative_to(root).parts) and p.suffix in ('.py','.json','.png','.jpg','.jpeg','.webp')}
(root/'manifest.json').write_text(json.dumps({'files':files},indent=2)+'\n')
