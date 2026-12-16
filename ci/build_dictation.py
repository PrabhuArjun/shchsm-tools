"""Deterministic signed D1.0.23 packaging. Run from this source tree. No signing key needed."""
from pathlib import Path
from hashlib import sha256
import sys,unicodedata,zipfile
repo=Path(__file__).resolve().parents[1]
def sha(p):
    return sha256(p.read_bytes()).hexdigest()
root=repo/'distributions/d1.0.23/Диктовщик-ШЧСМ'
def package():
 names=['VERSION','glossary.txt','prompt-b.txt','corrections.txt','ИНСТРУКЦИЯ.txt','УСТАНОВИТЬ.command','УДАЛИТЬ.command','ЛИЦЕНЗИИ.txt','LICENSE','a/mac/Транскрибировать.command','a/Player.html','feedback/Обновить словарь.command','feedback/Сообщить о проблеме.command','feedback/Проверить обновления.command','vocabulary/known-hallucinations.txt','vocabulary/tail-artifacts.txt','b/anti_hallucination.py','b/check-glossary.py','b/check-update.sh','b/check_update.py','b/dictation-block.lua.template','b/record.py','b/requirements.txt','b/transcribe.py','b/vad.py','FILES.sha256','FILES.sig','ДЛЯ-ВЛАДЕЛЬЦЕВ-CLAUDE-CODE.txt']
 found=[unicodedata.normalize('NFC',p.relative_to(root).as_posix()) for p in root.rglob('*') if p.is_file()]
 assert sorted(found)==sorted(names),set(found)^set(names)
 for name in ['a/mac/Транскрибировать.command','a/Player.html']:
  assert (root/name).read_bytes()==(repo/'distributions/t1.3.1/Transcribator-SHCHSM'/name[2:]).read_bytes()
 dest=Path(sys.argv[1])
 with zipfile.ZipFile(dest,'w') as z:
  manifest=[]
  for name in names+['SOURCES.sha256']:
   i=zipfile.ZipInfo(root.name+'/'+name,(2026,12,17,0,0,0));i.create_system=3
   i.external_attr=(0o100755 if name.endswith(('.command','.sh')) else 0o100644)<<16
   if name=='SOURCES.sha256':b=''.join(manifest).encode()
   else:
    b=(root/name).read_bytes()
    src=root/name if not name.startswith('a/') else repo/'distributions/t1.3.1/Transcribator-SHCHSM'/name[2:]
    manifest.append(f'{root.name}/{name}|{sha(root/name)}|{src.relative_to(repo)}|{sha(src)}\n')
   z.writestr(i,b)
 print(dest,sha(dest))
if __name__=='__main__':package()
