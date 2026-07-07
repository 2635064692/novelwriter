# Dify《写作助手-章节正文内容生成》工作流解析

- 状态：`derived-from-external-workflow`
- 来源：外部 Dify workflow 导出文件《写作助手-章节正文内容生成.yml》
- 分析方式：**静态解析 YAML**；本文未实际调用外部 HTTP 接口或运行工作流
- 配套源码提取：`docs/references/dify/chapter-content-generation-workflow-source-extracts.md`

## 1. 工作流目标

这是一个面向“小说章节正文生成”的**带记忆校验闭环的章节写作流水线**，不是单纯的一次性文生文流程。

它的大致职责分成 6 段：

1. 读取当前章节规划数据、前一章全文、历史章节图谱摘要原料。
2. 把历史图谱原料整理成适合写作阶段消费的 Markdown 摘要。
3. 基于剧情蓝图、文风、角色档案、世界观和前文衔接生成章节初稿。
4. 让两个独立 LLM 分支分别构造：
   - **知识图谱检索任务**
   - **向量库检索任务**
5. 将检索结果送入“记忆校验”编辑节点，生成审稿意见；若有问题，则进入“正文内容修改”分支继续打磨。
6. 输出最终正文，回写业务服务，并更新 `chapter_content` 步骤状态。

从职责上看，它更像一个**章节写作 + 连续性校对 + 记忆服务回查 + 定稿回写**的自动编排器。

## 2. 顶层元数据

| 项目 | 值 |
| --- | --- |
| App 名称 | `写作助手-章节正文内容生成` |
| App 模式 | `workflow` |
| Icon | `🤖` |
| YAML 版本 | `0.3.0` |
| 外部插件依赖 | `langgenius/openai_api_compatible:0.0.12` |
| 会话变量 | `0` |
| 环境变量 | `0` |
| 节点数 | `32` |
| 连线数 | `34` |
| 节点类型 | `start / code / http-request / llm / loop / loop-start / loop-end / if-else / assigner / end` |

补充观察：

- `retriever_resource.enabled = true`，但图中没有 Dify 原生 retriever 节点，真正的“检索”来自业务 HTTP 接口。
- 文件上传、语音转文本、文本转语音、敏感词规避都未启用。
- 所有 HTTP 调用都走同一基础地址，并且都配置为 `no-auth`。

## 3. 输入与前置约束

### 3.1 Start 节点入参

流程入口要求 3 个字段：

| 变量 | 标签 | 类型 | 必填 | 用途 |
| --- | --- | --- | --- | --- |
| `book_name` | 书名 | text-input | 是 | 拉取当前章 / 前一章正文，以及正文回写 |
| `chapter_number` | 章节编码 | number | 是 | 拉取当前章、计算前一章、状态回写 |
| `novel_code` | 书名编号 | text-input | 是 | 拉取历史图谱摘要数据、步骤状态回写、知识图谱检索任务生成 |

### 3.2 固定基础地址与派生变量

`预定义` 代码节点直接返回：

```python
{
  "common_ip": "http://172.18.0.12:9904",
  "pre_chapter_num": chapter_number - 1
}
```

这意味着整个流程：

- 强依赖一个**写死的内网服务地址**；
- 通过 `pre_chapter_num` 派生“前一章正文”查询参数；
- 没有通过 Dify 环境变量做环境隔离。

### 3.3 上游接口的隐含数据契约

#### A. 当前章节详情：`GET /api/get_chapter_detail`

`内容获取 -> 汇总` 这段并不做字段筛选，而是直接 `json.loads(body)` 后把整个对象原样透传给下游提示词，因此可以推断该接口返回值至少应包含下面这些字段中的多数：

| 字段 | 下游用途 |
| --- | --- |
| `step_2_content` | 章节大纲 / 分镜蓝图 |
| `writing_feature` | 叙事文风指令 |
| `character_feature` | 角色档案 |
| `novel_project` | 世界观法则 |
| `chapter_review` | 前情回顾卡（修订阶段使用） |
| `chapter_name` | 当前章节名 |
| `main_text` | 当前章节正文（静态引用中基本未消费） |
| `chapter_details_thinks` | 当前工作流中未见消费 |
| `optimize_text` | 当前工作流中未见消费 |

静态观察表明：`汇总` 节点把接口 body 原样返回了，但当前 YAML 里真正被下游 prompt 使用的主要是 `step_2_content / writing_feature / character_feature / novel_project / chapter_review`。

#### B. 前一章正文：`GET /api/get_chapter_detail`

`前一章正文内容获取 -> 前一章内容汇总` 只读取：

```json
{
  "main_text": "上一章全文"
}
```

并输出为 `pre_chapter_main_text`，供正文生成与正文修改阶段用于章节衔接。

#### C. 历史章节必要信息：`GET /api/get_current_chapter_details_necessary`

`HTTP 请求 7 -> 历史章节内容获取` 只读取：

```json
{
  "history_chapter_record": "图谱或历史章节汇总原料"
}
```

然后交给 `LLM 6` 进一步整理成 Markdown 版“前情回顾摘要”。

## 4. 总体执行拓扑

```mermaid
flowchart TD
    A[开始\nbook_name chapter_number novel_code] --> B[预定义\ncommon_ip + pre_chapter_num]

    B --> C1[内容获取\nGET /api/get_chapter_detail]
    B --> C2[前一章正文内容获取\nGET /api/get_chapter_detail]
    B --> C3[HTTP 请求 7\nGET /api/get_current_chapter_details_necessary]

    C1 --> D1[汇总\n透传当前章节详情]
    C2 --> D2[前一章内容汇总\n提取 main_text]
    C3 --> D3[历史章节内容获取\n提取 history_chapter_record]
    D3 --> D4[LLM 6\n图谱摘要精炼]
    D4 --> D5[代码执行 10\n提取 markdown]

    D1 --> L[循环\n最多 5 轮]
    D2 --> L
    D5 --> L

    L --> F{条件分支 2\ntype == create?}
    F -- true --> G1[正文内容生成\nLLM: parallel-gemini-2.5-flash]
    F -- false --> G2[正文内容修改\nLLM: parallel-gemini-2.5-pro]

    G1 --> H[代码执行 6\n统一抽取 markdown 正文]
    G2 --> H

    H --> I{手动退出循环判断\nloop_number == 0?}
    I -- true --> J[变量赋值 2\nnew_content = content]
    J --> K[退出循环]

    I -- false --> M1[对抗内容-知识图谱\nLLM 生成 KG 校验任务]
    I -- false --> M2[对抗内容-向量库\nLLM 生成 VDB 校验任务]

    M1 --> N[对抗内容获取\n提取 JSON]
    M2 --> N
    N --> O1[知识图谱检索\nPOST /api/search_episode]
    O1 --> O2[向量检索\nPOST /api/retrieve_knowledge_batch]
    O2 --> P[记忆库内容汇总\n合并 KG/VDB 返回]
    P --> Q[记忆校验\nLLM 审稿]
    Q --> R[修改意见汇总\nNA / editorial_report]
    R --> S[变量赋值\n更新 loop 状态]

    K --> T[定稿内容-提取\n打包 main_text]
    T --> U[正文内容保存\nPOST /api/update_novel_chapter]
    U --> V[步骤状态更新\nPOST /api/step_success_update]
    V --> W[结束\n输出 final text]
```

## 5. 节点分组解析

## 5.1 入口与基础配置

### 5.1.1 开始（`start`）

- 节点 ID：`1750642992070`
- 入参：`book_name`、`chapter_number`、`novel_code`
- 作用：提供本轮章节生成所需的业务主键。

### 5.1.2 预定义（`code`）

- 节点 ID：`1750750760155`
- 输出：`common_ip`、`pre_chapter_num`
- 作用：统一提供业务服务基础地址，以及“前一章”查询编号。

## 5.2 三路预取：当前章、上一章、历史图谱摘要原料

### 5.2.1 内容获取（`http-request`）

- 节点 ID：`1750643922882`
- 方法：`GET`
- URL：`{{common_ip}}/api/get_chapter_detail`
- Query：
  - `chapter_num={{chapter_number}}`
  - `novel_name={{book_name}}`
- 描述：节点注释写明其面向“第二部分内容 / 时间线内容 / 世界观内容 / 主要人物特征”。

### 5.2.2 汇总（`code`）

- 节点 ID：`1750645889435`
- 逻辑：仅 `json.loads(arg1)` 后原样返回 body
- 影响：本节点本质上是一个“类型桥接节点”，并未做任何筛选或兜底。

### 5.2.3 前一章正文内容获取（`http-request`）

- 节点 ID：`1752372874271`
- 方法：`GET`
- URL：`{{common_ip}}/api/get_chapter_detail`
- Query：
  - `chapter_num={{pre_chapter_num}}`
  - `novel_name={{book_name}}`

### 5.2.4 前一章内容汇总（`code`）

- 节点 ID：`1752372930293`
- 逻辑：从响应体中提取 `main_text`，输出为 `pre_chapter_main_text`

### 5.2.5 HTTP 请求 7（`http-request`）

- 节点 ID：`1754491317055`
- 方法：`GET`
- URL：`{{common_ip}}/api/get_current_chapter_details_necessary`
- Query：
  - `novel_code={{novel_code}}`
  - `chapter_number={{chapter_number}}`

### 5.2.6 历史章节内容获取（`code`）

- 节点 ID：`17544913803430`
- 逻辑：从响应体中提取 `history_chapter_record`

### 5.2.7 LLM 6（`llm`）

- 节点 ID：`1754491461729`
- 模型：`qwen-coder-small`
- 作用：把图谱风格的 `nodes + relationships` 历史数据精炼成更适合写作使用的 Markdown 摘要。
- 输出重点：
  - 角色-事件关系
  - 角色可使用物品
  - 角色可使用技能
  - 角色-角色关系
  - 角色-组织关系

### 5.2.8 代码执行 10（`code`）

- 节点 ID：`1754491507707`
- 逻辑：提取 `LLM 6` 输出中的最后一个 ```markdown 代码块
- 输出：`history_record_markdown`

## 5.3 正文生成主分支

### 5.3.1 循环（`loop`）

- 节点 ID：`1750650988640`
- `loop_count = 5`
- 初始变量：
  - `is_continue = 1`
  - `type = create`
  - `editorial_report = ""`
  - `new_content = ""`
  - `loop_number = 0`

这个 loop 的设计意图很清楚：

- 首轮走 `create` 分支生成初稿；
- 后续若有审稿意见，则切到 `update` 分支生成修订稿；
- 最多迭代 5 次。

但从**纯静态配置**看，loop 存在两处可疑点：

1. `手动退出循环判断` 用 `loop_number == 0` 直接出循环，而 `loop_number` 初始值也恰好是 `0`；
2. loop 额外配置了一个 break condition：`['1750657534990', 'result'] == 0`，但 `修改意见汇总` 节点并没有 `result` 输出字段。

因此可以推测：

- 要么运行时依赖了 Dify 的某种内置 loop 语义；
- 要么这个循环控制配置经历过演化，YAML 中已经残留部分历史配置。

仅凭静态解析，**无法 100% 还原运行时退出逻辑**，但可以明确看出它意图实现“生成 -> 校验 -> 修改 -> 再校验”的闭环。

### 5.3.2 条件分支 2（`if-else`）

- 节点 ID：`1750657733342`
- 条件：当 `loop.type == "create"` 时走“正文内容生成”；否则走“正文内容修改”。

### 5.3.3 正文内容生成（`llm`）

- 节点 ID：`1750657230909`
- 模型：`parallel-gemini-2.5-flash`
- 职责：在首次生成阶段，根据结构化蓝图写出正文初稿。

它的 prompt 组合了以下输入：

- `step_2_content`：本章剧情规划 / 分镜蓝图
- `writing_feature`：本章文风模板
- 固定字数要求：`3000 ~ 3500` 中文字
- `novel_project`：核心世界观法则
- `history_record_markdown`：历史章节浓缩摘要
- `pre_chapter_main_text`：前一章全文

这是整个工作流中**唯一负责“从规划直接生成正文”**的节点。

### 5.3.4 代码执行 6（`code`）

- 节点 ID：`1750657768030`
- 输入：`create_content`、`update_content`
- 逻辑：
  - 优先取 `update_content`，否则取 `create_content`
  - 若输出中出现 `</think>`，则截掉前缀 reasoning
  - 尝试抽取最后一个 ```markdown 代码块；抽不到时回退原文
- 输出：统一字段 `content`

它相当于“生成 / 修改分支的公共收口节点”。

## 5.4 记忆校验与修改闭环

### 5.4.1 手动退出循环判断（`if-else`）

- 节点 ID：`1750774243636`
- 条件：`loop_number == 0`
- 作用：决定是直接出循环，还是进入记忆校验支路。

### 5.4.2 对抗内容-知识图谱（`llm`）

- 节点 ID：`1750657273518`
- 模型：`gemini-2.5-pro`
- 职责：不是直接抽取图谱，而是**为知识图谱服务生成一组自然语言校验查询任务**。

输出数组中每项都包含：

- `novel_code`
- `query_text`
- `verification_focus`
- `node_labels`
- `edge_types`

它的目标是让后端 `/api/search_episode` 去验证新文本里的：

- 物品状态是否与历史矛盾
- 地点规则是否被违反
- 角色关系是否前后冲突
- 其他值得事实核查的结构化问题

### 5.4.3 对抗内容-向量库（`llm`）

- 节点 ID：`1750667759003`
- 模型：`gemini-2.5-pro`
- 职责：生成向量库验证任务，而不是直接做检索。

输出任务字段包括：

- `task_id`
- `description`
- `query_text`
- `verification_focus`
- `weight`
- `top_k`

它更关注的是：

- 行为模式是否连贯
- 情绪转折是否合理
- 主题与氛围是否延续
- 哪些验证项更重要、应该检索多少条历史相似记录

### 5.4.4 对抗内容获取（`code`）

- 节点 ID：`1750657277806`
- 逻辑：
  - 对两个 LLM 输出都先尝试剥离 `</think>` 前缀
  - 再抽取最后一个 ```json 代码块
  - 默认回退值为 `[]`
- 输出：`kg_check`、`vec_check`

**维护备注：** 代码注释仍写着“截取 `</details>` 标签之后的内容”，但实现实际切的是 `</think>`，说明注释与实现已经漂移。

### 5.4.5 知识图谱检索（`http-request`）

- 节点 ID：`1750657514358`
- 方法：`POST`
- URL：`{{common_ip}}/api/search_episode`
- Body：来自 `kg_check`

### 5.4.6 向量检索（`http-request`）

- 节点 ID：`1750657523445`
- 方法：`POST`
- URL：`{{common_ip}}/api/retrieve_knowledge_batch`
- Body：来自 `vec_check`

### 5.4.7 记忆库内容汇总（`code`）

- 节点 ID：`1750670341051`
- 逻辑：分别 `json.loads(kg)` 与 `json.loads(vex)`
- 输出：
  - `kg_verification_results`
  - `vdb_verification_results`

### 5.4.8 记忆校验（`llm`）

- 节点 ID：`1750657526086`
- 模型：`parallel-gemini-2.5-pro`
- 职责：扮演“诺奖级文学编辑”，综合以下材料做审稿：
  - `chapter_outline`
  - `original_text`
  - `kg_verification_results`
  - `vdb_verification_results`
  - `character_dossiers`

它输出的 Markdown 审稿报告会标出：

- 🔴 逻辑硬伤
- 🟡 人设不符
- 🟣 设定矛盾
- 📝 执行偏差
- 🟠 叙事臃肿
- 🔵 优化建议
- 🧠 记忆库待更新

如果没有问题，则要求直接输出 `NA`。

### 5.4.9 修改意见汇总（`code`）

- 节点 ID：`1750657534990`
- 逻辑：
  - 抽取最后一个 ```markdown 代码块
  - 若结果为 `NA`，则 `is_goon = 0`
  - 否则 `is_goon = 1`
  - 同时对 `loop_number` 做 `-1`
- 输出：
  - `editorial_report`
  - `is_goon`
  - `loop_number`

### 5.4.10 变量赋值（`assigner`）

- 节点 ID：`1750658154472`
- 写回 loop 状态：
  - `is_continue = is_goon`
  - `type = update`
  - `editorial_report = 审稿报告`
  - `new_content = 当前正文`
  - `loop_number = 递减后的 loop_number`

### 5.4.11 正文内容修改（`llm`）

- 节点 ID：`1750657776253`
- 模型：`parallel-gemini-2.5-pro`
- 职责：接收 `original_text + editorial_report`，在尽量保留原创风格的前提下生成修订版。

该 prompt 同时再次注入：

- `writing_feature`
- `character_feature`
- `step_2_content`
- `novel_project`
- `chapter_review`
- `pre_chapter_main_text`

说明“修订阶段”不是盲改，而是重新对齐**风格、人设、大纲、世界观、前情与章节衔接**。

## 5.5 定稿回写与结束

### 5.5.1 变量赋值 2（`assigner`）

- 节点 ID：`1750774367933`
- 作用：当流程决定直接退出 loop 时，把当前 `content` 写入 `loop.new_content`

### 5.5.2 定稿内容-提取（`code`）

- 节点 ID：`1750994888741`
- 逻辑：把 `loop.new_content` 与 `novel_name/chapter_number` 封装为：

```json
{
  "main_text": "最终正文",
  "novel_name": "书名",
  "chapter_number": 章节号
}
```

### 5.5.3 正文内容保存（`http-request`）

- 节点 ID：`1750994882957`
- 方法：`POST`
- URL：`{{common_ip}}/api/update_novel_chapter`
- 作用：把最终正文回写业务服务。

### 5.5.4 步骤状态更新（`http-request`）

- 节点 ID：`1752908097754`
- 方法：`POST`
- URL：`{{common_ip}}/api/step_success_update`
- Body：

```json
{
  "novel_code": "{{novel_code}}",
  "chapter_number": {{chapter_number}},
  "step_str": "chapter_content"
}
```

### 5.5.5 结束（`end`）

- 节点 ID：`1750757448954`
- 最终输出：`loop.new_content`，字段名为 `text`

也就是说，**YAML 对外显式暴露的是最终章节文本，而不是审稿报告、检索任务或中间校验细节**。

## 6. 外部接口清单

| 顺序 | 接口 | 方法 | 作用 |
| --- | --- | --- | --- |
| 1 | `/api/get_chapter_detail` | GET | 获取当前章节详情数据 |
| 2 | `/api/get_chapter_detail` | GET | 获取前一章全文 |
| 3 | `/api/get_current_chapter_details_necessary` | GET | 获取历史图谱摘要原料 |
| 4 | `/api/search_episode` | POST | 根据 KG 校验任务检索知识图谱 |
| 5 | `/api/retrieve_knowledge_batch` | POST | 根据向量任务检索历史记忆摘要 |
| 6 | `/api/update_novel_chapter` | POST | 回写最终章节正文 |
| 7 | `/api/step_success_update` | POST | 标记 `chapter_content` 步骤成功 |

共同点：

- 全部调用同一基础地址 `http://172.18.0.12:9904`
- 全部为 `no-auth`
- 全部启用 retry（3 次，100ms）
- 全部 timeout 配置为 `0`（依赖默认 / 无限风格配置）

## 7. 关键数据流总结

### 7.1 三类写作上下文来源

| 来源 | 提供内容 | 主要消费节点 |
| --- | --- | --- |
| 当前章节详情 | 本章大纲、文风、人设、世界观、前情卡等 | 正文生成 / 记忆校验 / 正文修改 |
| 前一章全文 | 开篇衔接依据 | 正文生成 / 正文修改 |
| 历史图谱摘要 | 长程历史连续性摘要 | 正文生成 |

### 7.2 两类“记忆校验任务”不是结果，而是检索查询

这个工作流非常关键的一点在于：

- `对抗内容-知识图谱` 不是直接写图谱；
- `对抗内容-向量库` 也不是直接抽记忆；

它们先产出**结构化查询任务**，再由业务 HTTP 接口去命中已有记忆服务。

也就是说，这个流程依赖的是“**外部已有记忆库**”，不是在本流程中构建记忆库。

### 7.3 审稿节点是闭环核心

整条链条真正决定是否继续迭代的，是 `记忆校验 -> 修改意见汇总 -> 变量赋值` 这一段：

- 如果审稿输出 `NA`，理论上应停止继续打磨；
- 如果有审稿列表，则切到 `update` 模式再次修订。

### 7.4 解析策略高度依赖 fenced code block

多个代码节点都依赖：

- ` ```markdown `
- ` ```json `
- 可选的 `</think>` 前缀剥离

这意味着若模型输出格式漂移：

- 轻则回退原文；
- 重则可能导致检索任务为空、正文提取不完整或审稿意见解析失败。

## 8. 设计特点与潜在风险

### 8.1 优点

1. **把写作与校验分开**：先生成，再用记忆服务回查，结构清晰。
2. **上下文比较完整**：同时引入章节大纲、角色档案、世界观、前一章全文、历史图谱摘要。
3. **审稿维度丰富**：不仅看事实一致性，也看人设、叙事、节奏与“展示而非告知”。
4. **修改阶段二次注入全部关键上下文**：修订不是局部 patch，而是再对齐完整创作框架。

### 8.2 风险 / 债务

1. **基础地址硬编码**
   - `common_ip` 写死在代码节点中，环境切换成本高。

2. **HTTP 全部无鉴权**
   - 如果服务边界扩大，存在安全风险。

3. **循环控制存在静态漂移迹象**
   - `loop_number` 初始值、手动退出条件和 break condition 之间存在可疑不一致。
   - `修改意见汇总` 并没有 `result` 输出，但 loop break condition 却引用了它。

4. **注释与实现不一致**
   - 至少两个代码节点的注释说处理 `</details>`，实际处理的是 `</think>`。

5. **部分上游字段目前处于“透传但未消费”状态**
   - 如 `chapter_details_thinks`、`optimize_text` 等，说明接口或工作流可能经历过裁剪/演化。

6. **请求体中混用结构化 JSON 与“字符串化 JSON”**
   - 例如正文保存节点先在代码里 `json.dumps`，再作为 Dify 的 JSON body 文本传出，契约可读性一般。

## 9. 如果继续治理，建议优先做什么

1. 把 `common_ip` 改为 Dify 环境变量或统一配置中心。
2. 给 7 个 HTTP 接口补鉴权头、签名或至少网关侧白名单。
3. 统一 fenced block 解析策略，并为“未抽到代码块”提供更明确的兜底与告警。
4. 复核 loop 控制逻辑，清理失效的 break condition / 变量命名漂移。
5. 清理 `汇总` 透传但未消费的字段，或者把它们明确记录成“预留能力”。
6. 如果要做可观测性，建议在 `End` 节点额外输出一份审稿摘要或迭代轮次统计。

## 10. 节点索引（便于回看 YAML）

| 节点 ID | 标题 | 类型 |
| --- | --- | --- |
| `1750642992070` | 开始 | start |
| `1750643922882` | 内容获取 | http-request |
| `1750645889435` | 汇总 | code |
| `1750650988640` | 循环 | loop |
| `1750650988640start` | `<untitled>` | loop-start |
| `1750657230909` | 正文内容生成 | llm |
| `1750657273518` | 对抗内容-知识图谱 | llm |
| `1750657277806` | 对抗内容获取 | code |
| `1750657514358` | 知识图谱检索 | http-request |
| `1750657523445` | 向量检索 | http-request |
| `1750657526086` | 记忆校验 | llm |
| `1750657534990` | 修改意见汇总 | code |
| `1750657733342` | 条件分支 2 | if-else |
| `1750657768030` | 代码执行 6 | code |
| `1750657776253` | 正文内容修改 | llm |
| `1750658154472` | 变量赋值 | assigner |
| `1750667759003` | 对抗内容-向量库 | llm |
| `1750670341051` | 记忆库内容汇总 | code |
| `1750750760155` | 预定义 | code |
| `1750757448954` | 结束 | end |
| `1750774243636` | 手动退出循环判断 | if-else |
| `1750774367933` | 变量赋值 2 | assigner |
| `1750774280384` | 退出循环 | loop-end |
| `1750994882957` | 正文内容保存 | http-request |
| `1750994888741` | 定稿内容-提取 | code |
| `1752372874271` | 前一章正文内容获取 | http-request |
| `1752372930293` | 前一章内容汇总 | code |
| `1752908097754` | 步骤状态更新 | http-request |
| `1754491317055` | HTTP 请求 7 | http-request |
| `17544913803430` | 历史章节内容获取 | code |
| `1754491461729` | LLM 6 | llm |
| `1754491507707` | 代码执行 10 | code |

