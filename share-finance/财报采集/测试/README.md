# 财报采集测试

本目录校验公告索引刷新逻辑。测试只使用临时目录，不读写采集缓存或归档 PDF。

在仓库根目录运行：

    python -m unittest discover -s "share-finance/财报采集/测试" -v

也可以在财报采集目录运行：

    python -m unittest discover -s 测试 -v

当前包含 test_announcement_index.py 一项：按行业刷新公告索引时保留其他公司的已下载报告，并验证同一批数据重复写入结果不变。新增采集逻辑时，优先为缓存复用、公告版本选择和索引合并补测试。