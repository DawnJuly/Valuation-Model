# scripts/data_v2 — 复评 .3 数据核验脚本

- snapshot/：评审基准快照（model.json SHA256 前12位 2DE900ED3C26 等）。
- verify_bps_leaders.py：bps=(归母权益−其他权益工具)/总股本 全 71 家核对；601088/601919 抽查；THS vs 东财 Q3 与龙头 TTM 差异定位。
- verify_coverage.py：采集清单 2021–2025 年报/2026Q3 覆盖统计；fcf5 null 清单。
- verify_leaders.py / verify_leaders_q3.py：龙头 TTM 数据源（THS 缓存 / 龙头TTM核验 JSON）抽查。
- verify_dividends.py：model.dividends 窗口 124 行核对、漏行定位（603288/000538）、送转调整（605499）、dps/div_count 一致性。
- extract_samples.py：6 家样本 THS 年度值 → TTM/roe5/adj5/fcf5/eps5/bps 与 model 对比（上一轮 01）。
- extract_taibao2022.py：太保 2022 年报 PDF 文本抽取尝试（版式失败，原值未取得）。
- 运行：C:\Users\23311\.dsh\dsh-runtimes\dsh-next-primary-runtime\dependencies\python\python.exe <script>；pypdf 在 复评-2026-12-14.3/scripts/data_v2/_libs（抽核用 review/scripts/data_v2/_libs）。
- 报告：../../data_v2.md。
