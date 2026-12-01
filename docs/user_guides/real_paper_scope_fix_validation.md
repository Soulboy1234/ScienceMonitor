# 真实论文漏收修订验收：2026-11-20

本轮执行 [真实论文漏收修订计划](../exec_plans/completed/2026-11-20_real_paper_scope_fix.md)，修复 R1/R2。范围核验基于 [原始复核记录](real_case_review_2026_11_20.md) 的 439 条历史采集记录；并非所有期刊来稿样本，不能估计总体召回率。

## 输入与修改边界

版本化输入为 `tests/fixtures/real_monitor_scope_cases.json`：保留全部 439 条原始数据库 row、旧 scope/新抓取/历史准入决定、实际来源模式；四篇已在线核验的 Crossref 原始标题/JATS 摘要包含来源 URL 与 UTC 获取时间。数据库记录本身保留 URL 与 fetched_at。负例及额外 Cassini 记录来自数据库，本轮没有重新在线核验，不能宣称已逐条在线复核。

测试只对 Crossref 摘要调用项目原有 `clean_abstract_text`，并与数据库逐字比较；没有翻译、改写、补词或更换来源模式。测试为 `tests/test_real_monitor_scope.py`，共 11 项。全量回放按 439 条记录遍历，包含六条无 DOI 记录，missing-source 以 fingerprint 校验。

运行时代码仅修改 `monitor_scope.py`：版本为 `scope-v5-real-space-objects`；补地球前震区、等离子体片、月球等离子体，MMS/Cluster 与同分句物理区域或波模联合提供证据；`lunar surface` 位置词不再单独触发排除。矿物、空间风化、撞击坑、FRB、地核对象等排除和原来源策略保留。没有 DOI 或标题白名单。

## 真实成员变化

| DOI | 旧决定 → 新决定 | 原始材料及结果 |
| --- | --- | --- |
| `10.1029/2025JA034871` | uncertain → include | 地球前震区、Cluster、弓激波；原 full 新抓取及历史均恢复 |
| `10.1029/2025JA034436` | uncertain → include | MMS 同分句 cusp 观测；原 full 新抓取及历史均恢复 |
| `10.1029/2025JA034891` | uncertain → include | 等离子体片、BBF、MMS 与重联；原 full 新抓取及历史均恢复 |
| `10.1126/sciadv.adw1162` | exclude → include | 太阳风依赖负离子和月球等离子体环境；原 watchlist 新抓取及历史均恢复 |
| `10.1029/2026JA035653` | uncertain → include | 回放中新发现的自然覆盖：Cassini 土星射电发射，原摘要用等离子体片变薄解释 PPO 相位组织；逐篇检查后接受其恢复，无额外生产特判 |

全库由 **412 include / 16 uncertain / 11 exclude** 变为 **417 / 12 / 10**；按实际来源模式新抓取保留 **411 → 416**，历史 scope 准入 **412 → 417**。除此五篇，其余 **434 条决定、新抓取与历史成员资格全部不变**，没有丢失原有成员。新抓取与 scope 总数差一仍由既有非研究标题策略决定。

四篇真实负例继续 exclude，原来源模式新抓取/历史均过滤：`10.1029/2025GL118718`（含太阳风的月壤风化/纳米铁）、`10.5194/angeo-44-1331-2026`（月球撞击坑地貌/矿物光谱）、`10.3847/1538-4357/aeb6a9`（FRB 吸收/闪烁）、`10.1126/science.aeh5267`（Joule heating 地核铁实验）。三篇原 include 热层对照 `10.1029/2025GL117874`、`10.1029/2025GL119835`、`10.1029/2025GL120471` 保持保留。

## 实际业务入口与隔离

隔离项目回放 12 篇原始记录（恢复五篇、热层三篇、负例四篇），按各自真实 source ID/mode 调用 `update(..., hydrate=False)`：抓取 12、保留 8。再将四篇历史负例一并放入隔离数据库，调用真实历史总结/周报入口：总结队列及实际周报统计均 8，数据库仍存 12，四篇负例未删除。439 条原始记录另进入隔离数据库复核 missing-source，所有原始空摘要候选与当前准入一致。

上述是**队列和统计验收**：测试在总结分析入口截取队列并登记测试 skip，实际报告统计 skipped=8、summarized=0，模型入口断言禁止调用。没有生成八篇科学总结，也没有冒充实际模型结果。网络由冻结元数据重放，缺来源诊断 I/O 被截取。未改分析、缓存、PDF、模板及科学文本生成链路，未重复冷模型或 real-eval；先前真实模型抽样的成功和历史失败仍见原复核记录。

pytest 对根仓库输出自动隔离；新增业务测试复制配置时排除 `local.paths.json`，分别设置独立输出/数据/状态/日志。CLI 检查使用隔离 OUTPUT/DATA/LOG，不设置 STATE，避免污染测试子进程。

## 检查与失败记录

| 检查 | 结果 |
| --- | --- |
| 原始四篇正例红测 | 4 failed、4 passed；失败来自 3 uncertain / 1 exclude |
| 定向测试 | 194 passed、27 warnings；包含 pipeline、round2、weekly followup 与新增真实测试 |
| 最终源码 default 内全量测试 | 648 passed、57 warnings、31.24s；原 637 项保留，新增 11 项 |
| Golden（default 内） | 3/3、updated=0 |
| doctor --consistency-only | exit 0、无警告 |
| entropy-check | exit 0、issues=0；预算未改 |
| harness-audit --no-write-report | exit 0、10/10、无 findings |
| harness-check --profile default | exit 0，pytest/doctor/resources/audit/计划/docs/Golden 均通过 |
| diff 与副作用 | `git diff --check` 通过；相对启动哈希，配置、PROJECT_CONFIG、标签、预算、Golden/真实生成 fixture 逐字未变 |

中间失败未隐去：首次全量检查由执行者传入 STATE_ROOT，而 test_runner 只清除 OUTPUT/DATA/LOG，导致临时测试项目共享状态，23 failed、625 passed；更正验证命令后通过，没有修改业务代码或测试期望去接受这些失败。首次 entropy 超预算 4 行；合并对象声明和任务上下文证据汇集，预算未调高。首次新增全库测试按 DOI 字典遍历遗漏无 DOI 记录，已修为逐条遍历，未改原始输入或生产行为。

运行证据在 `tmp/real_scope_fix_20261120/`：启动状态/哈希、逐条旧新 `full_replay.json`、失败及最终 gate/entropy/doctor/audit 日志。持久证据为上述 fixture、测试、本记录和归档计划。最终源码检查通过后归档；没有发布、提交或推送。本轮有限真实样本不能保证未来所有学科边界无误判。
