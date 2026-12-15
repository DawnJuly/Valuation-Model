
import os,sys,glob
sys.stdout.reconfigure(encoding='utf-8')
base=r'D:\Files\06_财报\a_share_finance\数据\采集缓存'
for d in ['ths', os.path.join('finance','ths')]:
    p=os.path.join(base,d)
    fs=os.listdir(p) if os.path.isdir(p) else []
    print(d, len(fs), [x for x in fs if x.startswith(('600276','688235','300760','002432','600600','000729','002714','300498','601628','601318','000858','600809'))][:30])
