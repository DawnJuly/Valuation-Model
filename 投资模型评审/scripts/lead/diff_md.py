from pathlib import Path
import difflib
a=Path(r'D:\Files\06_财报\投资优先级汇总.md').read_text(encoding='utf-8').splitlines()
b=Path(r'D:\Files\06_财报\投资模型评审\rebuild_test\投资优先级汇总.md').read_text(encoding='utf-8').splitlines()
for line in difflib.unified_diff(a,b,'root','rebuild',n=1,lineterm=''):
    print(line)
