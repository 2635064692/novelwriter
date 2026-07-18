# Live 多维对比报告 — novel_1

> 2026-07-16 · `.env` Neo4j + bge-m3  
> 28 次检索（14 query × gateway/service）全部成功  
> 打包对比：旧 = raw top5 强制保活；新 = rank + recall_guard(cap5, fallback2)

## 1. 测试矩阵

| 维 | ID | query | 金样 must |
|----|-----|-------|-----------|
| exact-entity | A1–A3 | 虎啸 / 孙悟空 / 禅杖 | 同名实体 |
| multi-entity | B1–B2 | 虎啸 禅杖 / 唐僧 八戒 | 双实体均在 top |
| relation-phrase | C1–C3 | 被虎啸惊吓 / 持有禅杖 / 贬走孙悟空 | 关键实体 + fact 片段 |
| semantic | D1–D5 | 老虎的叫声 / 白虎出现的山岭 / 西行取经的人 / 和尚用的兵器 / 约束猴子的咒语 | 无专名字面 → 语义目标 |
| noise | E1 | 现代互联网算法 | 应低相关 |

## 2. 向量层（raw）结论

| 维 | must 召回 | top1=must | 备注 |
|----|-----------|-----------|------|
| exact-entity | **100%** | **100%** | 专名 hybrid 极稳 |
| multi-entity | **100%** | 100%* | B1 双实体 raw #1/#2 |
| relation-phrase | **100%** | 100% | 实体可召回；边序噪声大 |
| semantic | **100%** | **100%** | 五条语义 query 金样均 top1/命中 |
| noise | n/a | n/a | 仍返回 10 条西游实体（图内最近邻） |

\* B2 top1 为猪八戒（must 之一）

**Service combined top3 ≡ Gateway dual top3**：14/14 完全一致 → 本库上 dual 节点序与 combined 高度重合，精度差在 **边通道 + 打包**。

## 3. 打包层 old → new（gateway）

### 3.1 聚合

| 维 | must_recall old→new | 实体 lexical 比 old→new | 边 lexical 比 old→new |
|----|---------------------|-------------------------|------------------------|
| exact-entity | 1.0 → **1.0** | **73% → 100%** | 53% → **64%** |
| multi-entity | 1.0 → **1.0** | **70% → 100%** | 60% → **80%** |
| relation-phrase | 1.0 → **0.83** | 7% → 11% | 20% → **33%** |
| semantic | 1.0 → **1.0** | 0% → 0%* | 0% → 0%* |
| noise | n/a | 仍 2 fallback | 仍 2 fallback |

\* 语义 query 字面 term 几乎不命中 name/fact（预期）；**靠 fallback 保留 raw 前列语义命中**。

### 3.2 关键 case

| case | 旧 pack 问题 | 新 pack |
|------|--------------|---------|
| A1 虎啸 | 白虎岭、紧箍儿咒纯噪声 | 5 实体全 L；边先 3 条「…虎啸…」fact |
| A3 禅杖 | 边 #1 无关沙僧 | 边首条 **慧明持有禅杖** |
| B1 虎啸 禅杖 | 实体夹松风禅院；边混噪声 | 双 must 保留；边优先 禅杖+虎啸 fact |
| C1 被虎啸惊吓 | 旧 must 全 | **唐僧** 因 query_terms 拆词/匹配严被挤出（must 0.5 丢）|
| D1 老虎的叫声 | 语义命中虎啸 top1 | pack 仍 **虎啸+白虎岭**（fallback）|
| D2 白虎出现的山岭 | 白虎岭 top1 | 保留 **白虎岭+虎啸** |
| D4 和尚用的兵器 | 棒+杖+噪声地点 | 保留 **如意金箍棒+禅杖** |
| D5 约束猴子的咒语 | 紧箍儿咒 top1 | 保留 **紧箍儿咒** |
| E1 噪声 | 塞满 5 无关 | **仅 2 fallback**，体量下降 |

### 3.3 语义维专项（High 置信度）

| query | raw top1 | 金样 | new pack 是否含金样 |
|-------|----------|------|---------------------|
| 老虎的叫声 | 虎啸 | 虎啸 | ✓ |
| 白虎出现的山岭 | 白虎岭 | 白虎岭 | ✓ |
| 西行取经的人 | 取经 | 取经/唐僧等 any | ✓ |
| 和尚用的兵器 | 如意金箍棒 | 棒/禅杖 | ✓ 棒+杖 |
| 约束猴子的咒语 | 紧箍儿咒 | 紧箍儿咒 | ✓ |

→ **bge-m3 语义召回对本库有效**；新 pack 用 fallback≤2 **未杀死语义 top**，同时砍掉 old top5 中后部噪声。

## 4. 关系短句维（中等风险）

- **边重排有效**：C1/C2/C3 均把相关 fact 提到 pack 前部。  
- **实体 must 有一处回退**：C1「被虎啸惊吓」新 pack 只有虎啸+白虎岭，**唐僧** 未 lexical 命中 query 整句/分词 → 被 cap 挤掉。  
  - 根因：query_terms 对「被/的」类功能字 + 分词策略；非向量失败。  
  - 缓解方向（未做）：关系短句对 raw 前列实体提高 fallback，或边端点 hydrate 后强制并入 fact 命中边的 endpoints。

## 5. 噪声控制

- E1「现代互联网算法」：图内仍有 10 近邻（无域外空结果——Graphiti 总会返回）。  
- 新 pack 从 5 压到 **2 fallback**，降低误导证据包数量；**不能**指望 lexical 滤掉跨域 query。

## 6. 总结表（改造收益）

| 目标 | Live 证据 | 判定 |
|------|-----------|------|
| 专名精度 | A* must=100%，ent_lex 73→100% | **达标** |
| 多实体 | B* 双 must 全保留 | **达标** |
| 语义召回 | D* 金样 top1 且 pack 保留 | **达标** |
| 关系 fact 优先 | C*/A* 边重排 | **达标** |
| 关系短句实体全 must | C1 丢唐僧 | **部分** |
| 跨域噪声归零 | E1 仍 2 fallback | **有界改善**，非清零 |
| dual vs combined 节点序 | 14/14 top3 同 | 本库节点侧增益小；边+打包为主 |

## 7. 建议（可选下一刀）

1. 关系短句：边 fact 命中时 **自动把 source/target 实体并入 entity pack**（不占 fallback）。  
2. 语义 query（分词后无 name 字面）：fallback 提到 3，或跳过 lexical 硬滤。  
3. E1 类：可对 max score 阈值/空 query 策略另议（MCP 亦非零结果）。
