
import csv,sys,os,glob
sys.stdout.reconfigure(encoding='utf-8')
base=r'D:\Files\06_财报'
for p in glob.glob(os.path.join(base,'**','采集清单.csv'),recursive=True): print('LIST',p)
for p in glob.glob(os.path.join(base,'**','同行扣非*'),recursive=True)+glob.glob(os.path.join(base,'**','*公告*标题*'),recursive=True): print('F',p)
