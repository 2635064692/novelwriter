# Dify《记忆库内容提取》工作流解析

- 状态：`derived-from-external-workflow`
- 来源：外部 Dify workflow 导出文件《记忆库内容提取.yml》
- 分析方式：**静态解析 YAML**；本文未实际调用外部 HTTP 接口或运行工作流
- 配套源码提取：`docs/references/dify/memory-content-extraction-workflow-source-extracts.md`

## 1. 工作流目标

这是一个围绕“小说章节”运行的三路并行加工流程：

1. 先从业务服务拉取章节正文。
2. 再把正文分别送入 3 条 AI 支路：
   - **向量记忆提取**：提炼章节记忆点，写入向量库。
   - **实体关系提取**：抽取知识图谱实体/关系，写入图谱库。
   - **章节回顾卡生成**：生成章节概要卡，并回写章节数据。
3. 三条支路都结束后，流程进入 `End`。

从职责上看，它不是一个“对话型”工作流，而是一个**章节内容离线加工 / 入库编排器**。

## 2. 顶层元数据

| 项目 | 值 |
| --- | --- |
| App 名称 | `记忆库内容提取` |
| App 模式 | `workflow` |
| Icon | `🤖` |
| YAML 版本 | `0.3.0` |
| 外部插件依赖 | `langgenius/openai_api_compatible:0.0.12` |
| 会话变量 | `0` |
| 环境变量 | `0` |
| 节点数 | `14` |
| 连线数 | `15` |

补充观察：

- `retriever_resource.enabled = true`，但本流程本身没有显式知识检索节点。
- 文件上传、语音转文本、文本转语音、敏感词规避均未启用。

## 3. 输入与前置约束

### 3.1 Start 节点入参

流程入口要求 3 个字段：

| 变量 | 标签 | 类型 | 必填 | 用途 |
| --- | --- | --- | --- | --- |
| `novel_name` | 书名 | text-input | 是 | HTTP 查询参数、章节概要回写 |
| `chapter_number` | 章节编码 | number | 是 | HTTP 查询参数、章节概要回写 |
| `novel_code` | 书名编码 | text-input | 是 | 图谱存储时作为 `group` |

### 3.2 固定基础地址

`预定义` 代码节点直接返回：

```python
{"common_ip": "http://172.18.0.12:9904"}
```

这意味着整个流程强依赖一个**写死的内网服务地址**，没有通过 Dify 环境变量做参数化。

## 4. 总体执行拓扑

```mermaid
flowchart TD
    A[开始\nnovel_name chapter_number novel_code] --> B[预定义\n输出 common_ip]
    B --> C[正文内容获取\nGET /api/get_chapter_detail]
    C --> D[正文内容提取\n解析 main_text/chapter_name]

    D --> E1[vector-记忆提取\nLLM: deepseek-v3]
    D --> E2[实体关系提取\nLLM: parallel-gemini-2.5-pro]
    D --> E3[第三部分概要提取\nLLM: parallel-gemini-2.5-pro]

    E1 --> F1[记忆内容-提取\n提取 markdown]
    F1 --> G1[向量库存储\nPOST /api/vector/add]

    E2 --> F2[结果获取\n清洗 think/json]
    F2 --> G2[知识图谱存储\nPOST /api/graph/add]

    E3 --> F3[代码执行 6\n提取 markdown]
    F3 --> G3[第三部分内容更新\nPOST /api/update_novel_chapter]

    G1 --> H[结束]
    G2 --> H
    G3 --> H
```

## 5. 节点逐个解析

### 5.1 开始（`start`）

- 节点 ID：`1750837677618`
- 作用：接收书名、章节号、书名编码。
- 没有默认值，也没有额外校验逻辑。

### 5.2 预定义（`code`）

- 节点 ID：`1750945684627`
- 作用：提供公共服务地址 `common_ip`。
- 输出：`common_ip: string`

这是一个纯常量节点，后续所有 HTTP 请求都依赖它。

### 5.3 正文内容获取（`http-request`）

- 节点 ID：`1750945721784`
- 方法：`GET`
- URL：`{{common_ip}}/api/get_chapter_detail`
- Query 参数：
  - `chapter_num={{chapter_number}}`
  - `novel_name={{novel_name}}`
- 鉴权：`no-auth`
- 重试：启用，最多 3 次，间隔 100ms

这个节点负责从业务服务拉取章节详情。

### 代码侧隐含的数据契约

下游 `正文内容提取` 节点会把响应体当成 JSON，并读取：

- `main_text`
- `chapter_name`

因此可以推断该接口至少要返回：

```json
{
  "main_text": "章节正文",
  "chapter_name": "章节标题或章节名"
}
```

### 5.4 正文内容提取（`code`）

- 节点 ID：`1750995583004`
- 输入：HTTP 响应 `body`
- 逻辑：`json.loads(arg1)` 后提取 `main_text` 与 `chapter_name`
- 输出：
  - `result`：正文文本
  - `chapter_name`：章节名

这是后面 3 条 AI 支路的公共上游。

### 5.5 支路 A：向量记忆提取

### 5.5.1 vector-记忆提取（`llm`）

- 节点 ID：`1750949249291`
- 模型：`deepseek-v3`
- 输出要求：一个 ```markdown 代码块```，内部按“一行一个记忆点”的形式输出。

Prompt 的核心目标是按 6 个维度抽取章节记忆：

1. 情节节点
2. 情感快照
3. 关键对话
4. 因果关系
5. 氛围描写
6. 主题线索

期望格式类似：

```markdown
主角利用智慧化解了与恶霸的冲突 (情节节点)
他的心一瞬间沉了下去，世界仿佛失去了所有颜色 (情感快照)
```

### 5.5.2 记忆内容-提取（`code`）

- 节点 ID：`17509492767990`
- 输入：上游 LLM 的 `text`、章节名
- 逻辑：
  - 查找最后一个 ` ```markdown ` 代码块
  - 取出其中正文
  - 组装为：

```json
{
  "content": "提取出的记忆点列表",
  "chapter_name": "章节名"
}
```

### 5.5.3 向量库存储（`http-request`）

- 节点 ID：`17509492780450`
- 方法：`POST`
- URL：`{{common_ip}}/api/vector/add`
- Query 参数：
  - `chapter_num={{chapter_number}}`
  - `novel_name={{novel_name}}`
- Body：JSON，实际值来自上一步生成的**字符串化 JSON**
- 鉴权：`no-auth`
- 重试：3 次，100ms

职责上，这条支路会把“章节记忆摘要”写入向量库。

### 5.6 支路 B：实体关系提取 / 图谱入库

### 5.6.1 实体关系提取（`llm`）

- 节点 ID：`1750949321189`
- 模型：`parallel-gemini-2.5-pro`
- 输出要求：` ```json ` 代码块中的知识图谱对象

Prompt 中定义了一套很重的图谱 schema，核心包括：

#### 实体类型

- `Character`
- `Event`
- `Faction`
- `Skill`
- `Item`
- `Location`
- `Concept`

#### 允许的关系类型

- `OWNS`
- `MEMBER_OF`
- `PARTICIPATED_IN`
- `IS_RELATED_TO`
- `LOCATED_AT`
- `AFFECTED_BY`
- `CAUSED`
- `PART_OF`

#### 输出结构

最终必须返回：

```json
{
  "entity": [...],
  "relation": [...]
}
```

Prompt 还包含几个强约束：

- **只保留被关系引用过的实体**，禁止孤立节点。
- 与章节相关的字段必须使用章节变量值。
- 关系必须落在提示词定义的网络边界内，不能任意扩展。

### 5.6.2 结果获取（`code`）

- 节点 ID：`1750949271061`
- 输入：
  - 图谱 LLM 输出 `text`
  - `novel_code`
  - `chapter_name`
- 主要逻辑：
  1. 优先按 `</think>` 把推理痕迹前缀剥掉。
  2. 再提取最后一个 ` ```json ` 代码块。
  3. 如果没找到代码块，则回退为原始文本。
  4. 组装为：

```json
{
  "content": "图谱 JSON 文本",
  "group": "novel_code",
  "chapter_name": "章节名"
}
```

#### 维护备注

这个节点里的辅助函数文档字符串提到的是 `</details>`，但实际代码切分的是 `</think>`；说明**注释与实现已经发生轻微漂移**。

### 5.6.3 知识图谱存储（`http-request`）

- 节点 ID：`1750949265186`
- 方法：`POST`
- URL：`{{common_ip}}/api/graph/add`
- Query 参数：
  - `chapter_num={{chapter_number}}`
  - `novel_name={{novel_name}}`
- Body：JSON，实际载荷来自上一步输出的**字符串化 JSON**
- 鉴权：`no-auth`
- 重试：3 次，100ms

职责上，这条支路负责把图谱抽取结果写入知识图谱服务。

### 5.7 支路 C：章节回顾卡生成 / 章节数据回写

### 5.7.1 第三部分概要提取（`llm`）

- 节点 ID：`1751013956619`
- 模型：`parallel-gemini-2.5-pro`
- 输出要求：` ```markdown ` 代码块中的“章节回顾卡”

Prompt 要求模型输出固定结构的 Markdown 对象，主要字段包括：

- `章节`
- `核心事件梗概`
- `新增悬念`
- `解决悬念`
- `结尾场景/悬念`
- `结尾原文摘要`

这个分支的目的不是写向量库或图谱，而是生成面向业务展示/回写的章节总结。

### 5.7.2 代码执行 6（`code`）

- 节点 ID：`1751015726351`
- 输入：
  - 概要 LLM 输出 `text`
  - `novel_name`
  - `chapter_number`
- 逻辑：提取最后一个 ` ```markdown ` 代码块，组装为：

```json
{
  "plot_summarize": "章节回顾卡 markdown 正文",
  "novel_name": "书名",
  "chapter_number": 123
}
```

### 5.7.3 第三部分内容更新（`http-request`）

- 节点 ID：`1751015762567`
- 方法：`POST`
- URL：`{{common_ip}}/api/update_novel_chapter`
- Query 参数：无
- Body：JSON，实际值来自上一步输出的**字符串化 JSON**
- 鉴权：`no-auth`
- 重试：3 次，100ms

这一步把“章节回顾卡”回写给业务服务。

### 5.8 结束（`end`）

- 节点 ID：`1750949284519`
- 上游输入：3 条支路都连到这里。
- End 节点显式暴露的输出只配置了：

```text
1750949265186.body
```

也就是说，**从 YAML 静态配置看，最终可见输出只绑定了“知识图谱存储”的响应体**；向量库存储与章节更新两支更像纯副作用分支。

## 6. 外部接口清单

| 顺序 | 接口 | 方法 | 作用 |
| --- | --- | --- | --- |
| 1 | `/api/get_chapter_detail` | GET | 按书名 + 章节号取正文 |
| 2 | `/api/vector/add` | POST | 存章节记忆摘要到向量库 |
| 3 | `/api/graph/add` | POST | 存实体关系 JSON 到图谱库 |
| 4 | `/api/update_novel_chapter` | POST | 回写章节概要卡 |

共同点：

- 全部调用同一基础地址 `http://172.18.0.12:9904`
- 全部配置为 `no-auth`
- 全部启用 HTTP retry

## 7. 关键数据流

### 7.1 上游正文契约

`正文内容获取 -> 正文内容提取` 这一段把服务响应收敛为：

- `result`：供 3 个 LLM 节点消费的正文文本
- `chapter_name`：供向量库 / 图谱分支标记章节

### 7.2 三条 LLM 分支的输出形态

| 分支 | LLM 输出类型 | 提取代码的容错策略 | 下游存储目标 |
| --- | --- | --- | --- |
| 向量记忆 | markdown | 找不到代码块时返回空字符串 | `/api/vector/add` |
| 实体关系 | json | 优先去掉 `</think>`，找不到代码块时回退原文 | `/api/graph/add` |
| 章节概要 | markdown | 找不到代码块时返回空字符串 | `/api/update_novel_chapter` |

这里有一个明显差异：**图谱分支对模型输出更宽容**，另外两支对 fenced code block 的依赖更强。

### 7.3 命名字段不完全统一

- 图谱分支使用 `novel_code -> group`
- 向量/正文回写分支使用 `novel_name`

这说明图谱服务与业务服务对“书籍标识”的字段约定并不完全一致。

## 8. 设计特点与潜在风险

### 8.1 优点

- 流程边界清晰：取正文、并行分析、分别入库。
- 三条 AI 支路职责分离，便于单独替换 prompt 或模型。
- 章节正文只拉取一次，避免重复调用上游内容接口。

### 8.2 风险 / 债务

1. **基础地址硬编码**
   - `common_ip` 写死在代码节点里，环境迁移成本高。

2. **HTTP 全部无鉴权**
   - 如果服务暴露到更宽的网络环境，安全风险较高。

3. **输出解析高度依赖 fenced code block**
   - 尤其是向量和章节概要分支，如果模型格式漂移，可能直接写入空内容。

4. **请求体是“字符串化 JSON”**
   - 下游接口需要自己再做一层 JSON 解析，接口契约不够直观。

5. **Prompt/注释漂移**
   - `结果获取` 的辅助函数注释与实际逻辑不一致，后续维护时容易误判。

6. **End 节点输出覆盖不完整**
   - 最终返回值只显式绑定图谱分支，另外两支执行结果更多只能从外部服务侧确认。

## 9. 如果要继续治理，建议优先做什么

1. 把 `common_ip` 改为 Dify 环境变量或上游统一配置。
2. 给 4 个 HTTP 接口补鉴权头或签名校验。
3. 统一三条支路的输出解析策略，至少对 markdown 分支增加“无代码块时回退原文”能力。
4. 让 HTTP Body 直接传结构化 JSON，而不是 JSON 字符串包一层 JSON。
5. 给 `End` 节点增加更明确的汇总输出，例如三路写入的状态与响应摘要。

## 10. 节点索引（便于回看 YAML）

| 节点 ID | 标题 | 类型 |
| --- | --- | --- |
| `1750837677618` | 开始 | start |
| `1750945684627` | 预定义 | code |
| `1750945721784` | 正文内容获取 | http-request |
| `1750995583004` | 正文内容提取 | code |
| `1750949249291` | vector-记忆提取 | llm |
| `17509492767990` | 记忆内容-提取 | code |
| `17509492780450` | 向量库存储 | http-request |
| `1750949321189` | 实体关系提取 | llm |
| `1750949271061` | 结果获取 | code |
| `1750949265186` | 知识图谱存储 | http-request |
| `1751013956619` | 第三部分概要提取 | llm |
| `1751015726351` | 代码执行 6 | code |
| `1751015762567` | 第三部分内容更新 | http-request |
| `1750949284519` | 结束 | end |
