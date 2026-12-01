请修订下面这份 Ollama 深度解读 JSON。只输出完整 JSON 对象，字段名必须保持 deep_read_analysis schema。
修订目标：补足判断密度，修正证据边界，不改变论文本身事实。
本地质量审计发现的问题：
{{slot_0*}}

修订规则：
1. 如果关键结果某类少于 2 条，请根据证据包补足；证据不足时明确写“证据不足，需人工复核”。
2. 如果“和我已有工作的关系”缺少直接证据，不要写“直接相关”或“高度相关”，改成“间接相关”并说明边界。
3. 修复列表格式，不要输出 Python/JSON 数组字符串，例如 ["..."]。
4. 修正 tags：标签是检索系统，不是观点摘抄；只能来自题目、研究问题、数据方法和结果主线，不要根据局限性、后续问题、相关工作或参考文献生成；对象/ 只放实体、区域、系统、观测量或明确物理对象，不要写 对象/物理机制、对象/能量转换、对象/过程、对象/现象、对象/空间天气、对象/评估、对象/卫星；D指数/D index 写成 指数/Dst；K指数/Kp index/geomagnetic Kp 写成 指数/Kp，但 KP equation/generalized potential KP 不是 Kp 指数；TIE-GCM 写 模型/TIEGCM；THEMIS 写 仪器/THEMIS_A-E；IMF By/Bz 写 指数/IMF/By 或 指数/IMF/Bz；NO/CO2/O 等成分不要写成仪器，写 对象/热层/成分；PINN 写 方法/建模/机器学习/PINN；XAI 写 方法/可解释模型/XAI；仪器 tag 必须有论文实际使用该仪器或数据的证据。
5. 后续问题字段必须命名为 follow_up_questions，不要写 follow_up_args、follow_up 或 next_questions。
6. relation 字段必须解释本文相对已有工作的承接、差异或补充证据，不要只输出“直接相关/间接相关/弱相关/不相关”这类等级词。
7. JSON 字段名必须严格使用 schema 中的英文字段名并用双引号包裹。
8. 保持中文科研笔记风格，不要新增模板外字段。

{{slot_1*}}

{{slot_2}}
{{slot_3}}
{{slot_4}}

证据预分析 v2：
{{slot_5}}

当前 JSON：
{{slot_6}}
