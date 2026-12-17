import subprocess, os, re, ast, json, collections
root=r'D:/Files/02_Projects/Valuation-Model'
os.chdir(root)
fs=subprocess.check_output(['git','-c','core.quotepath=false','ls-files','-z']).decode('utf-8').split('\0')
fs=[f for f in fs if f]
text_ext={'.py','.md','.mjs','.json','.csv','.txt','.gitignore','.gitattributes'}
content={}
for f in fs:
    if os.path.splitext(f)[1] in text_ext or f in ('.gitignore','.gitattributes'):
        try: content[f]=open(f,encoding='utf-8-sig').read()
        except Exception as e: content[f]=''
# refs: for each file, occurrences in other tracked text files (basename or relpath)
print('TRACKED',len(fs))
by_base=collections.defaultdict(list)
for f in fs: by_base[os.path.basename(f)].append(f)
for f in fs:
    base=os.path.basename(f)
    hits=[]
    for g,t in content.items():
        if g==f: continue
        if base in t or f in t:
            hits.append(g)
    print('REF',len(hits),f)
    for h in hits: print('   ',h)
