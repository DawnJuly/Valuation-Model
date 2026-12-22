# 采集测试

[test_announcement_index.py](test_announcement_index.py) 验证公告索引的合并和保存行为，确保对报告期增量采集时保留其他既有记录。

在仓库根运行下面的命令。

```powershell
python -B -m unittest discover -s "采集/测试" -v
```

当公告匹配、数据源或索引处理方式改变时，应核对本测试及[采集清单](../数据/采集清单.csv)的实际覆盖。
