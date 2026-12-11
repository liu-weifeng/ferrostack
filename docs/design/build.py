import sys
h=open('helmet.txt').read()
for n in sys.argv[1:]:
    s=open('src/'+n).read().replace('@@HELMET@@',h)
    open('canvas/project/'+n,'w').write(s); print(n,len(s))
