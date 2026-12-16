import os, pathlib, subprocess, zipfile, hashlib, json, re, shutil, base64

repo=pathlib.Path(__file__).resolve().parents[1]
from build_transcriber import package
out=repo/'windows-evidence';out.mkdir(exist_ok=True)
archive=out/'transcribator-shchsm.zip'
package(archive)
digest=hashlib.sha256(archive.read_bytes()).hexdigest()
(out/'SHA256SUMS').write_text(digest+'  transcribator-shchsm.zip\n')
expanded=out/'Проверка установки с пробелами'
with zipfile.ZipFile(archive) as z:z.extractall(expanded)
win=expanded/'Transcribator-SHCHSM/windows'
env=os.environ.copy();env.pop('PSMODULEPATH',None);env['SHCHSM_AUTOMATED']='1'
# Exclude runner-preinstalled ffmpeg so the shipped installer downloads its own.
system=pathlib.Path(env['SYSTEMROOT']);env['PATH']=';'.join(str(x) for x in [system/'System32',system,system/'System32/WindowsPowerShell/v1.0'])
checks=[]
def run(bat,args=(),extra=None,tag='run',ok=True,consent=True):
 e=env.copy();e.update(extra or {})
 command='call "'+str(bat)+'" '+ ' '.join('"'+str(x)+'"' for x in args)
 answer=b'INSTALL T1.3.1\r\n' if consent and bat.name=='1-Install.bat' else b'\r\n'
 p=subprocess.run('cmd.exe /d /s /c "'+command+'"',env=e,input=answer,capture_output=True,timeout=1200)
 (out/(tag+'.log')).write_bytes(p.stdout+b'\nSTDERR\n'+p.stderr)
 if ok and p.returncode!=0:raise AssertionError((tag,p.returncode,p.stdout[-3000:].decode('utf8',errors='replace')))
 if not ok and p.returncode==0:raise AssertionError(tag+' incorrectly succeeded')
 return p

# Parse all shipped PowerShell scripts using Windows PowerShell before execution.
for script in win.glob('*.ps1'):
 code="[void][scriptblock]::Create([IO.File]::ReadAllText($env:TSH_PARSE_SOURCE))"
 parse_env=env.copy();parse_env['TSH_PARSE_SOURCE']=str(script)
 subprocess.run(['powershell.exe','-NoProfile','-EncodedCommand',base64.b64encode(code.encode('utf-16-le')).decode()],env=parse_env,check=True)
# No consent must mean no writes or downloads.
cancelled=out/'cancelled'
assert run(win/'1-Install.bat',extra={'SHCHSM_TEST_ROOT':str(cancelled)},tag='declined',ok=False,consent=False).returncode==2
assert not cancelled.exists()
checks.append('decline before writes')
# New runner profile: actual dependencies, model, native Desktop and launcher.
run(win/'1-Install.bat',tag='install')
root=pathlib.Path(env['USERPROFILE'])/'.transcriber-shchsm'
desktop=subprocess.check_output(['powershell.exe','-NoProfile','-Command',"[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); [Environment]::GetFolderPath('Desktop')"]).decode('utf-8-sig').strip()
base=pathlib.Path(desktop)/'Транскрибатор ШЧСМ'
assert (base/'ТРАНСКРИБИРОВАТЬ.bat').exists()
glossary = root/'glossary.txt'
with glossary.open('ab') as stream:
 stream.write(b'\n# personal glossary test\n')
expected = glossary.read_bytes()
run(win/'1-Install.bat',tag='upgrade')
assert glossary.read_bytes() == expected
checks.append('personal glossary preserved on reinstall')
special=out/'install-check-ru-special & !.wav';shutil.copy2(repo/'ci/install-check-ru.wav',special)
run(base/'ТРАНСКРИБИРОВАТЬ.bat',[special],tag='transcribe-russian')
texts=list((base/'Готовые тексты').glob('install-check-ru*.txt'));assert texts
text=texts[0].read_text(encoding='utf-8-sig').lower()
for keyword in ['провер','запись','текст','учител','служени']:assert keyword in text,(keyword,text)
shutil.copy2(texts[0],out/'result-ru.txt')
def check_player(txt):
 html = txt.with_suffix('.html').read_text(encoding='utf8')
 data = re.search(r'<script id="data" type="application/octet-stream">([^<]+)</script>',html)
 assert data and base64.b64decode(data[1],validate=True) == txt.with_suffix('.srt').read_bytes()
check_player(texts[0])
checks.append('offline HTML contains exact SRT bytes')
checks+=['fresh-profile install', 'native Desktop launcher', 'actual large-v3-turbo Russian transcription with & and ! filename']
inbox=base/'Положите аудио сюда';shutil.copy2(repo/'ci/install-check-ru.wav',inbox/'install-check-ru-100% & !.wav')
run(base/'ТРАНСКРИБИРОВАТЬ.bat',tag='transcribe-inbox-special')
assert any('100% & !' in p.name for p in (base/'Готовые тексты').glob('*.txt'))
checks+=['inbox mode preserves percent, ampersand and exclamation filename']
before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (base/'Готовые тексты').iterdir()}
invalid=out/'invalid-audio.wav';invalid.write_text('This is not audio')
run(base/'ТРАНСКРИБИРОВАТЬ.bat',[invalid],tag='decode-failure',ok=False)
assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (base/'Готовые тексты').iterdir()}
checks+=['decode failure returns nonzero; existing results preserved']
engine=root/'bin/whisper-cli.exe'; saved=engine.with_suffix('.saved'); engine.rename(saved)
try:
 engine.write_bytes(b'not an executable')
 run(base/'ТРАНСКРИБИРОВАТЬ.bat',[repo/'ci/install-check-ru.wav'],tag='engine-failure',ok=False)
 assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (base/'Готовые тексты').iterdir()}
finally:
 engine.unlink(missing_ok=True); saved.rename(engine)
checks+=['engine failure returns nonzero; existing results preserved']
# Wrong expected hash must fail before engine extraction or model download.
original=(win/'Install.ps1').read_bytes()
patched=original.decode('utf-8-sig').replace('b1514ebc099765e39fa37eb780b92a140a94c86bb0b3b3d98226b38825979732','0'*64)
assert '0'*64 in patched
negative=out/'negative-install';(negative/'bin').mkdir(parents=True)
for name in ('ffmpeg.exe','ffprobe.exe'):shutil.copy2(root/'bin'/name,negative/'bin'/name)
try:
 (win/'Install.ps1').write_text(patched,encoding='utf-8-sig')
 assert b'ENGINE_SHA256_MISMATCH' in run(win/'1-Install.bat',extra={'SHCHSM_TEST_ROOT':str(negative)},tag='bad-engine-hash',ok=False).stdout
finally: (win/'Install.ps1').write_bytes(original)
assert not (negative/'bin/whisper-cli.exe').exists()
checks+=['wrong engine checksum fails before installation']
badff=out/'badff'
patched=original.decode('utf-8-sig').replace('b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd','0'*64)
assert '0'*64 in patched
try:
 (win/'Install.ps1').write_text(patched,encoding='utf-8-sig')
 assert b'FFMPEG_SHA256_MISMATCH' in run(win/'1-Install.bat',extra={'SHCHSM_TEST_ROOT':str(badff)},tag='bad-ffmpeg',ok=False).stdout
finally: (win/'Install.ps1').write_bytes(original)
assert not list((badff/'bin').iterdir())
checks.append('wrong converter checksum stops before extraction')
extra=root/'bin/unexpected-test.dll'
assert not extra.exists()
try:
 extra.write_bytes(b'benign test data')
 assert b'UNEXPECTED_LIBRARY' in run(base/'ТРАНСКРИБИРОВАТЬ.bat',[special],tag='extra-library',ok=False).stdout
finally: extra.unlink()
checks.append('unknown library stops processing')
(out/'RESULT.json').write_text(json.dumps({'status':'PASS','sha256':digest,'checks':checks,'platform':'GitHub Actions windows-2022 x64','limits':['not a physical user PC','Microsoft runtime preinstalled by runner; missing-runtime recovery not physically tested']},ensure_ascii=False,indent=2))
print(json.dumps({'status':'PASS','sha256':digest,'checks':checks}))
