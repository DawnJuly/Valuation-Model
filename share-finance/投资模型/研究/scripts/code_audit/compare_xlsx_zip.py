import openpyxl, zipfile, hashlib, sys, os, re
orig=r'D:/Files/02_Projects/Valuation-Model/投资优先级与估值模型.xlsx'
new=r'D:/AI/DSH-File/_work/file_audit17/out_rebuild/投资优先级与估值模型.xlsx'
for label,p in (('orig',orig),('new',new)):
    z=zipfile.ZipFile(p)
    print(label, os.path.getsize(p), hashlib.sha256(open(p,'rb').read()).hexdigest()[:16], len(z.namelist()), 'members')
zo=zipfile.ZipFile(orig); zn=zipfile.ZipFile(new)
so=set(zo.namelist()); sn=set(zn.namelist())
print('only orig:',sorted(so-sn)); print('only new:',sorted(sn-so))
for n in sorted(so&sn):
    a=zo.read(n); b=zn.read(n)
    if a!=b:
        print('DIFF member',n,len(a),len(b),hashlib.sha256(a).hexdigest()[:8],hashlib.sha256(b).hexdigest()[:8])
        if n.endswith('.xml') and len(a)<200000:
            # show first differing segment
            import difflib
            ta=a.decode('utf8',errors='replace'); tb=b.decode('utf8',errors='replace')
            sm=difflib.SequenceMatcher(None,ta,tb)
            for tag,i1,i2,j1,j2 in sm.get_opcodes():
                if tag!='equal':
                    print('  ',tag,repr(ta[max(0,i1-80):min(len(ta),i2+80)]),'->',repr(tb[max(0,j1-80):min(len(tb),j2+80)]))
