import difflib
a=open(r"D:\Files\06_财报\投资优先级汇总.md",encoding="utf-8").read().split("\n")
b=open(r"D:\Files\06_财报\投资模型评审\scripts\code\out\rebuild\投资优先级汇总.md",encoding="utf-8").read().split("\n")
print("lines orig/reb:",len(a),len(b))
for line in difflib.unified_diff(a,b,"orig","rebuilt",lineterm="",n=1):
    if line.startswith(("---","+++","@@")) or line.startswith(("-","+")):
        print(line[:400])
