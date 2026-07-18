# Live 对比报告 — novel_1 / Graphiti

> 时间：2026-07-16  
> 环境：`.env` → Neo4j `192.168.201.148:7687`，embedder `BAAI/bge-m3`  
> 查询：`虎啸`；辅查：`虎啸 禅杖`  
> 路径：`scripts/graphiti_search_live.py`

## 1. 跑通矩阵

| 路径 | 命令要点 | 结果 |
|------|----------|------|
| Service combined | `--mode combined --via service` | nodes=10 edges=10 OK |
| Service node | `--mode node` | nodes=10 edges=0 OK |
| Service edge | `--mode edge` | nodes=0 edges=10 OK |
| Gateway dual | `--via gateway` | nodes=10 edges=10 OK |
| 辅查 combined/gateway | `虎啸 禅杖` | 均 OK；节点含「禅杖」 |

**契约 live 验证**：`mode=node` 无边、`mode=edge` 无点，与 MCP 分 recipe 一致；gateway 为 dual 聚合。

## 2. 原始检索 Top（query=`虎啸`）

**节点序（combined / node / gateway 一致）**

| # | name | 类型 | 与「虎啸」关系 |
|---|------|------|----------------|
| 1 | **虎啸** | Event | exact name ✓（金样 M3） |
| 2 | 白虎岭 | Location | 名称无「虎啸」· 语义近邻 |
| 3 | 猪八戒 | Character | summary 含虎啸语境 |
| 4 | 上路西行 | Event | summary 关联 |
| 5 | 紧箍儿咒 | Skill | **纯噪声**（name/summary 均无） |
| 6–10 | 孙悟空/取经/慧明/岔路/唐僧 | … | 部分 summary 命中 |

**边 Top（edge / combined / gateway）**

| # | fact 摘要 | fact 含「虎啸」 |
|---|-----------|----------------|
| 1 | 沙僧认为孙悟空有本事… | 否 |
| 2 | 唐僧被虎啸惊吓 | **是** |
| 3 | 猪八戒撺掇… | 否 |
| 4 | 猪八戒听到虎啸后准备打虎 | **是** |
| 5 | 唐僧想起孙悟空… | 否 |
| 6 | 慧明听到虎啸后… | **是** |
| 7–10 | 驱逐/护送等 | 否 |

边通道 **fact 命中 3/10**；raw 序把无关 IS_RELATED_TO 顶到第 1。

## 3. 改造前 vs 后（find 打包层，同 raw gateway 结果模拟）

> 说明：Graphiti 向量层结果序在 dual 与 combined 上对本 query 高度重合；**精度收益主要来自 find 的 rank + recall_guard**（及 recipe/limit 能力），不是换模型。

| 指标 | 改造前（旧 find：强制保活 + 无 rank） | 改造后（rank + recall_guard cap5+fb2） |
|------|--------------------------------------|----------------------------------------|
| 实体 packs（模拟 top 行为） | 常塞满噪声/弱命中，**无 term 仍保活** | 优先 exact/lexical；**无 match 不强制保活** |
| Top5 实体 pure noise（name&summary 皆无「虎啸」） | 2/5（白虎岭、紧箍儿咒） | **0/5**（白虎岭/紧箍儿咒被挤出；5 条均为 L 或 summary 命中） |
| 打包实体列表 | 虎啸, 白虎岭, 猪八戒, 上路西行, 紧箍儿咒 | **虎啸, 猪八戒, 上路西行, 慧明, 唐僧**（全 L） |
| Top5 边 fact 无「虎啸」 | **3/5** | pack 内 **2/5**（3 L + 2 fallback） |
| 边 pack 优先 | raw 序（噪声边 #1） | **先 3 条 AFFECTED_BY 虎啸 fact**，再 2 fallback |
| M3 金样「虎啸」实体 | 在 raw #1 | **仍在 pack** ✓ |
| M5 `search_` 次数 | combined=1 | dual **=2**（契约） |

### 辅查 `虎啸 禅杖`

- combined/gateway 节点 #1 虎啸、#2 **禅杖**，松风禅院/慧明等进入列表。  
- 边出现 `OWNS 慧明持有禅杖` 与 `AFFECTED_BY 唐僧被虎啸惊吓`，双通道可同时服务「物」与「事件」。

## 4. 分层结论

| 层 | Live 结论 | 置信度 |
|----|-----------|--------|
| Service recipe 分 mode | 行为符合预期（node 无边 / edge 无点） | **High** |
| Gateway dual | 与 service 分通道结果可拼；空 query 未测 live | **High** |
| 向量召回噪声 | 仍有 ~50% 节点仅弱相关；需打包层 | **High** |
| find rank+guard | 去掉纯噪声实体、边 fact 命中优先；fallback 保留语义槽 | **High**（模拟与代码路径一致） |
| vs MCP 全量 parity | 5+5 产品 cap；schema 未暴露 mode/center | 按 plan 非目标 |

## 5. 残余问题 / 后续

1. **白虎岭** 名称无 term 但语义相关——当前可能被 guard 丢掉；若产品要保留地点近邻，可提高 fallback 或对 Location 标签加权（**未做**）。  
2. 边 fallback 仍会带进「沙僧/贬悟空」类邻接噪声——属 recall_guard 设计取舍。  
3. 未测 center distance recipe live（需有效 center uuid）。  
4. M2′ 人工金样表可把本报告 Top 标为「应保留/应丢」固化进 fixtures。

## 6. 原始产物

- `/tmp/live_combined.json` `live_node.json` `live_edge.json` `live_gateway.json`  
- `/tmp/live_rel_combined.json` `live_rel_gateway.json`
