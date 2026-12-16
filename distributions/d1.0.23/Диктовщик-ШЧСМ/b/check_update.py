"""Check only the signed release description. Never fetch or run the ZIP here."""
import base64, json, pathlib, re, subprocess, sys, tempfile, time
HOME=pathlib.Path.home()/'.dictation-tool'
KEY=b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAp6aR822I5qbSTXTKQTOW
WlAfl+tJJJUHrSpkAGwFZZ8Ys5NYh4vcST5tSw4FhzvFLZ/Bij1x0/N+jjUTXXZs
am7L61c/zm2ucThviqwvA4v7zCJrr3OhsbO3fB0u0TT44j7RTDBVstsaBrC4CppL
VYspzkECw/XSf0xlQwSUqIItbwtvZwwIjWsoUZVGnHS6d6/gTWJyCgNd1j0Qtdvc
KFXTbKoBIWGPphD/WriceiHfVAXKUodU6Qp6nZt65Y3ytZxcF0piy+MaXKuht/XY
R60ETxEtqPX4LWjU6aN5YYLYkovUa/0JbDrHspgdGOylYJYhdFXvhlYNaALGvwc6
UrxkoAwHlSOwnEJKsJDHY8DhyNG9wzUBcxyEXqyVc1tq4Nxb/+qoSIonditpOKgV
tTXNiC8cHZAKzZjfThysoKb7ZHe7pOmgk8KR/LMeXlo2ty0KHNYcX9wQLPiedo8D
pinfs9QO5xqoxdvVO6gIFGpI97u7LOtw0Sxq0aybKOGhAgMBAAE=
-----END PUBLIC KEY-----
"""
URL='https://api.github.com/repos/PrabhuArjun/shchsm-tools/releases/latest'

def version(text):
    if not re.fullmatch(r'(0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}',text):raise ValueError()
    return tuple(map(int,text.split('.')))

def verify(release,now):
    if (release.get('draft') is not False or release.get('prerelease') is not False or
        release.get('immutable') is not True or not re.fullmatch(r'[td][0-9.]{5,20}',release['tag_name'])):raise ValueError()
    m=re.search(r'^<!-- shchsm-v1 ([A-Za-z0-9+/=]{32,3000}) ([A-Za-z0-9+/=]{512}) -->\r?$',release['body'],re.M)
    if not m:raise ValueError()
    data,sig=(base64.b64decode(part,validate=True) for part in m.groups())
    with tempfile.TemporaryDirectory(dir=HOME/'private') as tmp:
        k=pathlib.Path(tmp)/'key';s=k.with_name('sig')
        k.write_bytes(KEY);s.write_bytes(sig)
        subprocess.run(['/usr/bin/openssl','dgst','-sha256','-verify',str(k),'-signature',str(s)],input=data,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=4,check=True)
    info=json.loads(data)
    if info['project']!='PrabhuArjun/shchsm-tools/v1' or info['tag']!=release['tag_name']:raise ValueError()
    if not (info['issued']<=now+300 and now<info['expires'] and 0<info['expires']-info['issued']<=366*86400):raise ValueError()
    for tool in ('transcribator','dictation'):
        a,=[i for i in release['assets'] if i['name']==tool+'-shchsm.zip']
        if not (a['digest']=='sha256:'+info[tool] and a['size']>0 and a['state']=='uploaded'):raise ValueError()
    version(info['d'])
    return info

def main():
    manual=sys.argv[1:]==['--manual']
    now=int(time.time())
    stamp=HOME/'private'/'last-verified'
    if not manual:
        if (HOME/'НЕ-ПРОВЕРЯТЬ-ОБНОВЛЕНИЯ').exists():return 0
        if stamp.is_file() and 0<=now-stamp.stat().st_mtime<7*86400:return 0
    with tempfile.TemporaryDirectory(dir=HOME/'private') as tmp:
        path=pathlib.Path(tmp)/'info'
        subprocess.run(['/usr/bin/curl','-q','--proto','=https','--max-filesize','256000','--max-time','15','-fsS',URL,'-o',str(path)],check=True,timeout=18)
        if path.stat().st_size>256000:raise ValueError()
        info=verify(json.loads(path.read_bytes()),now)
    latest=version(info['d'])
    if latest<version((HOME/'VERSION').read_text().strip()):raise ValueError()
    if stamp.exists() and latest<version(stamp.read_text().strip()):raise ValueError()
    with tempfile.NamedTemporaryFile(dir=stamp.parent,delete=False) as f:
        f.write(info['d'].encode('ascii'))
    pathlib.Path(f.name).replace(stamp)
    if latest>version((HOME/'VERSION').read_text().strip()):
        if manual:print('D'+info['d'])
        return 10
    return 0

if __name__=='__main__':
    try:sys.exit(main())
    except Exception:sys.exit(2)
