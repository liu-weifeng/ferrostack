import re,sys
BG={'#fff':'#161b2c','#ffffff':'#161b2c','#f5f6f8':'#0e1220','#fafbfc':'#131829','#dfe3ea':'#232a40','#e9ecf1':'#1d2336',
'#c7ced9':'#303a58','#b3bac8':'#4a526b','#eef0f4':'#1d2336','#e6f0fb':'#1c2c4d','#b8d3f0':'#2a4374','#f4f8fd':'#17223a',
'#e3f5ec':'#15301f','#fcf1de':'#322312','#fbe6e6':'#321414','#fffaf1':'#241c10','#fff7f7':'#241010','#f3c98a':'#6b4a1a','#f0b4b4':'#6b2626',
'#1d6cd6':'#2a73cc','#1659b3':'#1f5fb0','#c22f2f':'#c43a3a','#1c2433':'#3a4560','#2b3445':'#d6dceb','#8a93a6':'#6b7693',
'#5b6478':'#99a3bd','#6b7488':'#8f99b3',
'#1b2b4a':'#3b4f78','#2c4a7c':'#4a679c','#3d68ad':'#5a83c4','#5b91dc':'#7aa6e6','#a6c6ee':'#b2cdf2','#e6edf7':'#2a3350','#c9d8ef':'#26314d',
'#9c2f12':'#ff7a4d','#d9572a':'#d9572a','#f0995f':'#a8441f','#f8d2b0':'#6b2e17',
'#f1f3f6':'#222a40','#fde3d3':'#3a2016','#cfe0f6':'#22365a','#0f3f86':'#9cc7f7','#257de0':'#338ced','#f47230':'#e76624','#8a5cd1':'#a07de0',
'#137a52':'#3dcb91','#8f560b':'#f0a847','#b42828':'#ed5d5d'}
FG=dict(BG); FG.update({'#fff':'#ffffff','#ffffff':'#ffffff','#1c2433':'#e6ebf5','#2b3445':'#d6dceb','#1d6cd6':'#5aa1ee','#1659b3':'#7ab6f3',
'#c22f2f':'#ed5d5d','#d98b1d':'#f0a847','#d93a3a':'#ed5d5d','#1ea672':'#3dcb91','#8a93a6':'#6b7693','#b3bac8':'#4a526b','#e6ebf5':'#e6ebf5'})
PROP=re.compile(r'([a-z-]+)\s*[:=]\s*["\']?[^;{}<>]*$')
def conv(s):
    out=[];last=0
    for m in re.finditer(r'#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b(?![0-9a-fA-F])',s):
        c=m.group(0).lower(); out.append(s[last:m.start()]); last=m.end()
        back=s[max(0,m.start()-160):m.start()]
        pm=PROP.search(back); prop=pm.group(1) if pm else ''
        fg = prop in ('color','stroke','fill')
        out.append((FG if fg else BG).get(c,c))
    out.append(s[last:]); s=''.join(out)
    s=re.sub(r'rgba\(20,30,50,\.(\d+)\)',lambda m:'rgba(0,0,0,.%d'%min(70,int(m.group(1))*4 if len(m.group(1))==2 else int(m.group(1))*40)+')',s)
    s=s.replace('rgba(28,36,51,.45)','rgba(0,0,0,.6)')
    s=re.sub(r'href="([A-Za-z]+)\.dc\.html"',r'href="\1-dark.dc.html"',s)
    s=s.replace('<html lang="zh-CN">','<html lang="zh-CN" data-theme="dark">')
    s=re.sub(r'<title>([^<]*)</title>',r'<title>\1（暗色）</title>',s,1)
    s=s.replace('</style>','html{color-scheme:dark}input,select,textarea{background:#1a2034;color:#e6ebf5;border-color:#303a58}\n</style>',1)
    s=s.replace("'#3a4560','全量","'#e6ebf5','全量")
    return s
for n in sys.argv[1:]:
    s=open('canvas/project/'+n).read()
    d=conv(s); o=n.replace('.dc.html','-dark.dc.html')
    open('canvas/project/'+o,'w').write(d); print(o, len(d))
