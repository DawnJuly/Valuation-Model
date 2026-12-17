import subprocess,os,json
root=r"D:/Files/02_Projects/Valuation-Model"
out=subprocess.check_output(["git","-C",root,"-c","core.quotepath=false","ls-files","-z"]).decode("utf-8")
files=[x for x in out.split("\0") if x]
for i,f in enumerate(files,1):
    p=os.path.join(root,f)
    print(f"{i:02d}\t{os.path.getsize(p)}\t{f}")
print("TOTAL",len(files))
