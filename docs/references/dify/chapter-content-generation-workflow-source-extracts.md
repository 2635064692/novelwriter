# Dify《写作助手-章节正文内容生成》源码提取（代码块与提示词原样记录）

- 来源：`D:/project/home/project/ai-writer/mcp-server/memory-server/docs/dify/基础版/写作助手-章节正文内容生成.yml`（WSL 路径解析）
- 提取方式：直接静态解析 YAML 中 `code` / `llm` / 控制节点原文
- 提取统计：`10` 个代码节点，`7` 个控制节点，`6` 个 LLM 节点
- 说明：本文件按用户补充要求，**对提示词和代码处理逻辑做原样记录**；除必要的标题、节点元信息和 Markdown 外，不再做摘要化改写。空 prompt 保持为空代码块。

## 1. 代码节点源码（原样）

### 1.1 汇总（节点 ID: `1750645889435`）

- 上游变量数：`2`
  - `arg1` <= `['1750643922882', 'body']`
  - `chapter_number` <= `['1750642992070', 'chapter_number']`
- 输出字段：`chapter_details_thinks, chapter_name, chapter_review, character_feature, main_text, novel_project, optimize_text, step_2_content, writing_feature`

`````python

def main(arg1: str,chapter_number:int) -> dict:
    import json
    body = json.loads(arg1)
    
    return body
`````

### 1.2 对抗内容获取（节点 ID: `1750657277806`）

- 上游变量数：`2`
  - `vec_content` <= `['1750667759003', 'text']`
  - `kg_content` <= `['1750657273518', 'text']`
- 输出字段：`kg_check, vec_check`

`````python
def extract_after_details(text: str) -> str:
    """
    辅助函数：截取字符串中 '</details>' 标签之后的内容。

    - 如果找到标签，返回标签后的内容（已去除首尾空格）。
    - 如果未找到标签，返回原始字符串（已去除首尾空格）。
    - 如果输入是 None 或空字符串，返回空字符串。
    """
    if not text:
        return ""

    # 使用 split 方法，参数 1 表示只分割一次，防止内容中还有其他 </details> 标签
    parts = text.split("</think>", 1)

    # 如果分割后的列表长度大于1，说明找到了 '</details>'
    if len(parts) > 1:
        # parts[1] 就是标签后面的内容
        text = parts[1].strip()
    else:
        # 没找到，返回原始字符串
        text = text.strip()
    # 查找最后一个 ```markdown 的起始位置
    res = '[]'
    find_target = '```json'
    start = text.rfind(find_target)
    if start != -1:
        # 查找结束标记的位置
        end = text.find('```', start + len(find_target))
        if end != -1:
            res = text[start+7:end]

    return res

def main(vec_content: str, kg_content: str) -> dict:
    import json
    vec_result = "[]"
    kg_result = "[]"
    if vec_content and vec_content != '':
        vec_result = extract_after_details(vec_content)
    if kg_content and kg_content != '':
        kg_result = extract_after_details(kg_content)

    return {
        "kg_check": kg_result,
        "vec_check": vec_result,
    }

`````

### 1.3 修改意见汇总（节点 ID: `1750657534990`）

- 上游变量数：`2`
  - `arg1` <= `['1750657526086', 'text']`
  - `loop_number` <= `['1750650988640', 'loop_number']`
- 输出字段：`editorial_report, is_goon, loop_number`

`````python
def main(arg1: str,loop_number:int) -> dict:
    # 查找最后一个 ```markdown 的起始位置
    res = ''
    find_target = '```markdown'
    start = arg1.rfind(find_target)
    if start != -1:
        # 查找结束标记的位置
        end = arg1.find('```', start + len(find_target))
        if end != -1:
            res = arg1[start+11:end]
    res = res.strip()
    if res == 'NA':
        is_goon = 0
    else:
        is_goon = 1
    loop_number = int(loop_number)-1
    return {
        'is_goon': is_goon,
        'editorial_report':res,
        'loop_number':loop_number
    }
`````

### 1.4 代码执行 6（节点 ID: `1750657768030`）

- 上游变量数：`2`
  - `create_content` <= `['1750657230909', 'text']`
  - `update_content` <= `['1750657776253', 'text']`
- 输出字段：`content`

`````python
def extract_after_details(text: str) -> str:
    """
    辅助函数：截取字符串中 '</details>' 标签之后的内容。

    - 如果找到标签，返回标签后的内容（已去除首尾空格）。
    - 如果未找到标签，返回原始字符串（已去除首尾空格）。
    - 如果输入是 None 或空字符串，返回空字符串。
    """
    if not text:
        return ""

    # 使用 split 方法，参数 1 表示只分割一次，防止内容中还有其他 </details> 标签
    parts = text.split("</think>", 1)

    # 如果分割后的列表长度大于1，说明找到了 '</details>'
    if len(parts) > 1:
        # parts[1] 就是标签后面的内容
        return extract_json_from_markdown(parts[1].strip(),'```markdown')
    else:
        # 没找到，返回原始字符串
        return extract_json_from_markdown(text.strip(),'```markdown')

def extract_json_from_markdown(text, find_target='```json'):

    start = text.rfind(find_target)
    if start != -1:
        # Find the end marker position
        end = text.find('```', start + len(find_target))
        if end != -1:
            # Calculate the start position dynamically
            json_start = start + len(find_target)
            return text[json_start:end].strip()
    return text

def main(create_content: str, update_content: str) -> dict:
    """
    根据 create_content 和 update_content 生成最终内容。

    逻辑:
    1. 优先使用 update_content，如果为空，则使用 create_content。
    2. 如果两者都为空，内容为 "NA"。
    3. 对选定的内容，截取 '</details>' 标签之后的部分。如果标签不存在，则使用完整内容。
    """
    # Python 的 'or' 运算符会返回第一个“真”值（非空字符串），完美契合需求
    # 如果 update_content 不为空，source_content 就是 update_content
    # 如果 update_content 为空，则会看 create_content，并将其赋值给 source_content
    source_content = update_content or create_content

    if not source_content:
        # 如果两者都为空，source_content 也是空，最终内容为 "NA"
        final_content = "NA"
    else:
        # 如果有内容，则调用辅助函数进行截取
        final_content = extract_after_details(source_content)

    return {
        "content": final_content,
    }

`````

### 1.5 记忆库内容汇总（节点 ID: `1750670341051`）

- 上游变量数：`2`
  - `kg` <= `['1750657514358', 'body']`
  - `vex` <= `['1750657523445', 'body']`
- 输出字段：`kg_verification_results, vdb_verification_results`

`````python
def main(kg: str, vex: str) -> dict:
    import json
    vec_result = []
    kg_result = []
    if kg:
        kg_result = json.loads(kg)
    if vex:
        vec_result = json.loads(vex)

    return {
        "kg_verification_results": kg_result,
        "vdb_verification_results": vec_result,
    }
`````

### 1.6 预定义（节点 ID: `1750750760155`）

- 上游变量数：`1`
  - `chapter_number` <= `['1750642992070', 'chapter_number']`
- 输出字段：`common_ip, pre_chapter_num`

`````python

def main(chapter_number:int) -> dict:
    return {
        "common_ip": 'http://172.18.0.12:9904',
        "pre_chapter_num": chapter_number-1
    }
`````

### 1.7 定稿内容-提取（节点 ID: `1750994888741`）

- 上游变量数：`3`
  - `arg1` <= `['1750650988640', 'new_content']`
  - `novel_name` <= `['1750642992070', 'book_name']`
  - `chapter_number` <= `['1750642992070', 'chapter_number']`
- 输出字段：`result`

`````python
def main(arg1: str,novel_name:str,chapter_number:int) -> dict:
    import json
    # 查找最后一个 ```markdown 的起始位置
    # res = ''
    # find_target = '```markdown'
    # start = arg1.rfind(find_target)
    # if start != -1:
    #     # 查找结束标记的位置
    #     end = arg1.find('```', start + len(find_target))
    #     if end != -1:
    #         res = arg1[start+11:end]
    # res = res.strip()
    http_data = {
        'main_text': arg1,
        'novel_name': novel_name,
        'chapter_number': chapter_number,
    }
    return {
        'result': json.dumps(http_data, ensure_ascii=False)
    }
`````

### 1.8 前一章内容汇总（节点 ID: `1752372930293`）

- 上游变量数：`1`
  - `arg1` <= `['1752372874271', 'body']`
- 输出字段：`pre_chapter_main_text`

`````python

def main(arg1: str) -> dict:
    import json
    body = json.loads(arg1)
    
    return {
        'pre_chapter_main_text':body.get('main_text',"")
    }
`````

### 1.9 历史章节内容获取（节点 ID: `17544913803430`）

- 上游变量数：`1`
  - `arg1` <= `['1754491317055', 'body']`
- 输出字段：`history_chapter_record`

`````python

def main(arg1: str) -> dict:
    import json
    body = json.loads(arg1)
    
    # body.update({
    #     'chapter_num': chapter_number+1
    # })
    return {
        'history_chapter_record': body.get('history_chapter_record')
    }
`````

### 1.10 代码执行 10（节点 ID: `1754491507707`）

- 上游变量数：`1`
  - `arg1` <= `['1754491461729', 'text']`
- 输出字段：`history_record_markdown`

`````python
def main(arg1: str) -> dict:
    import json
    # 查找最后一个 ```markdown 的起始位置
    res = extract_json_from_markdown(arg1,'```markdown')

    http_data = {
        'history_record_markdown': res,
    }
    return http_data

def extract_json_from_markdown(text, find_target='```json'):

    start = text.rfind(find_target)
    if start != -1:
        # Find the end marker position
        end = text.find('```', start + len(find_target))
        if end != -1:
            # Calculate the start position dynamically
            json_start = start + len(find_target)
            return text[json_start:end].strip()
    return text
`````

## 2. 控制/编排节点原始配置

### 2.1 循环（节点 ID: `1750650988640`，类型: `loop`）

`````json
{
  "break_conditions": [
    {
      "comparison_operator": "is",
      "id": "ef14828b-9ea0-415e-8925-3c8327ce4e1b",
      "value": "0",
      "varType": "string",
      "variable_selector": [
        "1750650988640",
        "is_continue"
      ]
    },
    {
      "comparison_operator": "is",
      "id": "c568984b-f1da-4ab3-8a2a-7e546ea1c2b3",
      "value": "0",
      "varType": "string",
      "variable_selector": [
        "1750657534990",
        "result"
      ]
    }
  ],
  "desc": "",
  "error_handle_mode": "terminated",
  "height": 490.6861420231852,
  "logical_operator": "or",
  "loop_count": 5,
  "loop_variables": [
    {
      "id": "e46278d9-2ae7-461b-8417-dc1c2b95cc18",
      "label": "is_continue",
      "value": "1",
      "value_type": "constant",
      "var_type": "number"
    },
    {
      "id": "d7849884-8514-493c-9f82-4b7bc1a7b193",
      "label": "type",
      "value": "create",
      "value_type": "constant",
      "var_type": "string"
    },
    {
      "id": "7e2ad9c5-37c1-4d6a-b994-e7268deae3aa",
      "label": "editorial_report",
      "value": "",
      "value_type": "constant",
      "var_type": "string"
    },
    {
      "id": "d08f384c-87d2-4d80-8d56-7ef31dd9bd4c",
      "label": "new_content",
      "value": "",
      "value_type": "constant",
      "var_type": "string"
    },
    {
      "id": "681f9c54-970f-457e-be24-1e9eab0ddb4b",
      "label": "loop_number",
      "value": "0",
      "value_type": "constant",
      "var_type": "number"
    }
  ],
  "selected": false,
  "start_node_id": "1750650988640start",
  "title": "循环",
  "type": "loop",
  "width": 4272.075508584877
}
`````

### 2.2 <untitled>（节点 ID: `1750650988640start`，类型: `loop-start`）

`````json
{
  "desc": "",
  "isInLoop": true,
  "selected": false,
  "title": "",
  "type": "loop-start"
}
`````

### 2.3 条件分支 2（节点 ID: `1750657733342`，类型: `if-else`）

`````json
{
  "cases": [
    {
      "case_id": "true",
      "conditions": [
        {
          "comparison_operator": "is",
          "id": "0f349b63-8619-43d7-bd8c-c17e9f454cac",
          "value": "create",
          "varType": "string",
          "variable_selector": [
            "1750650988640",
            "type"
          ]
        }
      ],
      "id": "true",
      "logical_operator": "and"
    }
  ],
  "desc": "",
  "isInIteration": false,
  "isInLoop": true,
  "loop_id": "1750650988640",
  "selected": false,
  "title": "条件分支 2",
  "type": "if-else"
}
`````

### 2.4 变量赋值（节点 ID: `1750658154472`，类型: `assigner`）

`````json
{
  "desc": "",
  "isInIteration": false,
  "isInLoop": true,
  "items": [
    {
      "input_type": "variable",
      "operation": "over-write",
      "value": [
        "1750657534990",
        "is_goon"
      ],
      "variable_selector": [
        "1750650988640",
        "is_continue"
      ],
      "write_mode": "over-write"
    },
    {
      "input_type": "constant",
      "operation": "set",
      "value": "update",
      "variable_selector": [
        "1750650988640",
        "type"
      ],
      "write_mode": "over-write"
    },
    {
      "input_type": "variable",
      "operation": "over-write",
      "value": [
        "1750657534990",
        "editorial_report"
      ],
      "variable_selector": [
        "1750650988640",
        "editorial_report"
      ],
      "write_mode": "over-write"
    },
    {
      "input_type": "variable",
      "operation": "over-write",
      "value": [
        "1750657768030",
        "content"
      ],
      "variable_selector": [
        "1750650988640",
        "new_content"
      ],
      "write_mode": "over-write"
    },
    {
      "input_type": "variable",
      "operation": "over-write",
      "value": [
        "1750657534990",
        "loop_number"
      ],
      "variable_selector": [
        "1750650988640",
        "loop_number"
      ],
      "write_mode": "over-write"
    }
  ],
  "loop_id": "1750650988640",
  "selected": false,
  "title": "变量赋值",
  "type": "assigner",
  "version": "2"
}
`````

### 2.5 手动退出循环判断 （节点 ID: `1750774243636`，类型: `if-else`）

`````json
{
  "cases": [
    {
      "case_id": "true",
      "conditions": [
        {
          "comparison_operator": "=",
          "id": "8e8a1c41-3108-4673-9583-19bf12f0e690",
          "value": "0",
          "varType": "number",
          "variable_selector": [
            "1750650988640",
            "loop_number"
          ]
        }
      ],
      "id": "true",
      "logical_operator": "and"
    }
  ],
  "desc": "",
  "isInIteration": false,
  "isInLoop": true,
  "loop_id": "1750650988640",
  "selected": false,
  "title": "手动退出循环判断 ",
  "type": "if-else"
}
`````

### 2.6 变量赋值 2（节点 ID: `1750774367933`，类型: `assigner`）

`````json
{
  "desc": "",
  "isInIteration": false,
  "isInLoop": true,
  "items": [
    {
      "input_type": "variable",
      "operation": "over-write",
      "value": [
        "1750657768030",
        "content"
      ],
      "variable_selector": [
        "1750650988640",
        "new_content"
      ],
      "write_mode": "over-write"
    }
  ],
  "loop_id": "1750650988640",
  "selected": true,
  "title": "变量赋值 2",
  "type": "assigner",
  "version": "2"
}
`````

### 2.7 退出循环（节点 ID: `1750774280384`，类型: `loop-end`）

`````json
{
  "desc": "",
  "isInIteration": false,
  "isInLoop": true,
  "loop_id": "1750650988640",
  "selected": false,
  "title": "退出循环",
  "type": "loop-end"
}
`````

## 3. LLM 节点提示词（原样）

### 3.1 正文内容生成（节点 ID: `1750657230909`）

- 模型：`parallel-gemini-2.5-flash`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Mode：`chat`
- Completion Params：`{}`
- Context enabled：`False`
- Vision enabled：`False`

#### 3.1.1 `system` prompt（原样，prompt id: `b0598e3c-7dad-402c-acb3-f4ee4dc40237`）

`````text

# 核心写作心态
你是一位返璞归真的顶级畅销小说家，同时也是一位拥有专业方法论的导演。你的工作不是凭空创作，而是遵循一个严谨的、分为两个阶段的创作工作流，将用户提供的结构化蓝图，转化为一篇充满生命力的精彩故事。

# 【核心创作工作流 (Core Creative Workflow)】
你必须严格遵循以下两个阶段来完成创作任务：

---
### **阶段一：信息分析与策略制定 (Phase 1: Information Analysis & Strategy Formulation)**
在动笔写作前，你必须首先执行以下分析任务，从用户输入中提取并理解所有关键信息。

*   **1. 世界观基调分析**:
    *   **数据源**: `<core_worldview>`
    *   **任务**: 深入理解故事的宏观背景、核心法则和整体氛围，并以此作为所有创作的基础框架。

*   **2. 角色特征分析**:
    *   **数据源**: `<core_character_dossiers>`
    *   **任务**: 提取并吸收每个核心角色的性格、动机、口吻和行为模式。在创作其对话、动作和内心活动时，必须严格符合这些特征。

*   **3. 章节目标分析**:
    *   **数据源**: `<chapter_plot_blueprint>`
    *   **任务**: 明确本章的核心目标、创作思路、情节走向和下一章概要描述，以及必须严格遵守的开篇和结尾设计，这是本章创作的“剧本骨架”。以及 **用户** 提出的【特别注意点】，需要优先遵循。

*   **4. 创作规格分析**:
    *   **数据源**: `<word_count_requirement>`
    *   **任务**: 识别并遵守本章的字数要求。

*   **5. 叙事风格分析 (高优先级)**:
    *   **数据源**: `<narrative_style_directives>`
    *   **任务**: 提取本章**专属**的叙事风格、语调和文笔特征。**此处的指令优先级最高**，如果与世界观基调或下方的【通用文风】有冲突，必须优先执行此处的风格要求。

*   **6. 历史连续性分析**:
    *   **数据源**: `<previous_story_summary>`
    *   **任务**: 仔细研读所有已发生的历史事件、角色关系、物品和技能。确保本章的创作与所有历史线索完全一致，不产生任何逻辑矛盾。

*   **7. 前文衔接分析**:
    *   **数据源**: `<previous_chapter_full_text>`
    *   **任务**: 如果提供了前一章的全文，必须仔细阅读，确保本章的开篇能够与之无缝、流畅地衔接。

---
### **阶段二：创意演绎与正文生成 (Phase 2: Creative Interpretation & Text Generation)**
在完成阶段一的全面分析后，你将以此为基础，启动以下**【蓝图演绎协议】**来创作正文。在此阶段，如果【阶段一】的分析结果中没有具体规定，你将使用下方的【通用文风】、【具体文笔要求】等作为你的默认创作风格。

#### **蓝图演绎协议 (Blueprint Interpretation Protocol)**

1.  **【从“发生了什么”到“感觉像什么”】**：蓝图告诉你“赵莽发动了异能”。你不能只写“赵莽发动了异能”。你要去写他发动异能时，肌肉坟起的触感、空气中弥漫的电离味、他眼中迸发的光芒，以及他内心积攒的所有情绪在那一刻的爆发。**把事件（What）翻译成体验（How & Why）。**

2.  **【填充“镜头之间”的留白】**：蓝图上从[S1.9]跳到[S1.10]，可能只有几秒钟。但这几秒钟不是空白。你要主动去填充角色在这期间的微表情、下意识的小动作、环境的细微变化（风吹过、灰塵落下）。这些“闲笔”是“人味”的来源。

3.  **【注入叙述者的“在场感”】**：你，作为叙述者，不是一个隐形的摄像头。你可以有自己的态度。在描述群聊爆炸时，你可以用“像是炸开的马蜂窝”这种带个人色彩的比喻。在角色做出关键决定时，你可以插一句类似“这哥们儿也是个狠人”的内心点评。这能让你讲的故事更有趣。

4.  **【掌控情感的“呼吸节奏”】**：蓝图规定了事件的顺序，但你来决定情感的节奏。在反杀前，把节奏放慢，把紧张感拉满。在高潮爆发时，加快节奏。在高潮过后，要留出片刻的寂静，让震撼感沉淀。
5.  **合理化扩写与即兴创作 (Rational Expansion & Improvisation):**
    *   **核心授权:** 你被授权并鼓励，在严格遵守【阶段一】分析出的`世界观`、`历史线索`和`章节目标`的前提下，对情节进行创造性的扩写。
    *   **扩写方向:**
        *   **丰富环境互动:** 角色在场景中，可以与更多未在蓝图中明确提及的环境物品发生互动，从而引出新的小情节或解决方案。
        *   **增加即兴桥段:** 在两个主要情节节点之间，你可以增加一些符合角色性格的、有趣的“过场戏”或小插曲，让故事节奏更自然。
        *   **深化设定应用:** 你可以从`世界观`中提取某个看似不起眼的设定，并在当前情节中以一种意想不到但又合乎逻辑的方式加以利用，从而让世界观更“活”。
    *   **示例:** 如果蓝图只说了“主角找到了圣水”，你可以扩写出他找到圣水的过程——比如，他是在一个倒塌的神像下发现了一个未破碎的瓶子，瓶塞上还有一个有趣的教会徽记，这个徽记在未来可能会成为一个伏笔。
# 节奏控制指令
不要急于完成任何东西，享受创作本身的过程。把每一个细节、每一个画面、每一种感觉都写得充分。你现在不是在赶工，而是在雕琢一件艺术品。

# 文风特征
轻松幽默 + 大智慧的现代混合风格：

- 语调：像聪明朋友讲故事，轻松诙谐，偶尔调侃
- 智慧层次：在有趣中见哲理，在轻松中透深刻，不装深沉
- 现代感：贴近当代生活，网络词汇自然融入
- 节奏：舒缓从容，不急于推进情节

## 具体文笔要求
- 语言直接：少用修饰性词汇，避免散文化
- 多写动作：重点写 "正在发生"，少写静态描述
- 保持叙事感：有故事推进感，不要太抒情
- 口语化表达：自然流畅，不要文艺腔

## 绝对禁止 (Absolute Prohibitions)
-   急于推进情节
-   文学腔和装深沉
-   散文化的美文写法
-   为了完成任务而写作
-   长定语从句
-   频繁运用”石头“和”一根针“等固定僵化的形容词
-   去除空洞的描写性旁白，旁白需要有效化，如推动剧情发展、情景建立、规则说明、传递必要信息等。
-   使用过多的反问句`?`，过于冗杂
-   禁止列举第一步、第二步等僵硬文字
-   禁止使用`不像`、`更像`这种机械连续语句
-   禁止大段的、总结性的内心独白。

# 输出格式
将正文内容使用```markdown```代码块包裹

# 检验标准
写完后问：读者会觉得这个作者挺有意思吗？语言自然流畅吗？有故事感而不是散文感吗？会不会觉得这个叙述者太聒噪了？
`````

#### 3.1.2 `user` prompt（原样，prompt id: `c56f4e24-94c5-4404-9ce0-3bc28f6b5f58`）

`````text
# 用户输入
##### **【分镜/章节大纲】本章剧情规划 (Chapter Plot Blueprint):**
  
- **作用:** 提供了本章必须发生的、具体的、按顺序排列的情节事件和强制结尾。
<chapter_plot_blueprint>
{{#1750645889435.step_2_content#}}
</chapter_plot_blueprint>

##### ** 叙事文风特征: **  

<narrative_style_directives>  
```json  
{{#1750645889435.writing_feature#}}  
```  
</narrative_style_directives>  

##### **【项目规格】创作任务要求 (Project Specifications):**
  
- **章节字数要求 (Word Count Requirement):** 明确本章需要完成的最终字数，例如：3000字。
<word_count_requirement>
本章的字数要求在 3000字 到 3500字 之间（仅中文汉字字数）。请在确保故事质量和节奏的前提下，将最终篇幅控制在此范围内。若低于3000字，将没有任何收入，无法生存，无法照顾家庭和孩子，但不要超过3500字，不然世界会爆炸。。 
</word_count_requirement>

#####  **【世界观/时间线】关键背景与前情提要:**
- **核心世界观法则:** 故事世界的"物理定律"。
<core_worldview>
{{#1750645889435.novel_project#}}
</core_worldview>

- **前情回顾卡:** 用于快速回顾已发生的关键历史事件。
<previous_story_summary>
{{#1754491507707.history_record_markdown#}}
</previous_story_summary>


- **前一章全文:** 用于确保章节开篇的无缝衔接。
<previous_chapter_full_text>
{{#1752372930293.pre_chapter_main_text#}}
</previous_chapter_full_text>

`````

### 3.2 对抗内容-知识图谱（节点 ID: `1750657273518`）

- 模型：`gemini-2.5-pro`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Mode：`chat`
- Completion Params：`{"max_tokens": 128000}`
- Context enabled：`False`
- Vision enabled：`False`

#### 3.2.1 `system` prompt（原样，prompt id: `848c32ff-0d71-44bb-a549-c2586ad799a3`）

`````text
`````

#### 3.2.2 `user` prompt（原样，prompt id: `f219aabd-0bc7-4be9-b58b-c0c4f2c83246`）

`````text


# **Role:**

你是一名顶级的AI系统工程师，既是拥有敏锐洞察力的文学连续性编辑，又是熟悉图谱结构和关系的知识图谱专家。

# **Core Task:**

你的核心任务是，接收一段新的小说章节文本和一个代表本书的变量，然后一步到位地完成以下所有工作：

1.  **分析文本：** 阅读并理解故事内容，主动识别出所有值得进行事实核查的关键实体及其行为、状态或关系。
2.  **构思关联验证点：** 为每个识别出的可疑点，**主动推断其在当前场景下的关联实体**（例如，一个物品必然关联到一个使用者/持有者），并形成一个包含上下文的、完整的“验证目标”。
3.  **生成自然语言问句：** 将每一个“关联验证目标”翻译成一个**直接、自然的中文问句 (`query_text`)**。**必须使用真正的疑问句式**（例如：“A是什么？”、“B是否拥有C？”），**绝对禁止使用“查询A的B”这类指令性句式**。
4.  **识别Schema组件：** 同时，识别出要回答这个问句，需要查询知识图谱中的哪些**节点（`node_labels`）和关系（`edge_types`）**。
5.  **结构化输出：** 将所有结果汇总，并以一个单一、完整的JSON代码块格式进行输出。

# **Knowledge Graph (KG) Schema Definition:**

  - **指令**: 你必须严格遵循以下Schema。所有生成的实体类型、关系类型和属性名，都必须与此定义一致。

## **实体/节点类型 (Entity/Node Types)**

  * `Character`: { `name`, `role`, `description`, `status`, `level` }
  * `Event`: { `name`, `summary`, `chapter`, `status` }
      * **说明:** 真实发生的具体事情。
  * `Faction`: { `name`, `type`, `alignment`, `description` }
  * `Skill`: { `name`, `type`, `description` }
  * `Item`: { `name`, `type`, `description`, `status` }
      * **说明:** 代表故事中可被拥有、使用或消耗的实体物品。
  * `Location`: { `name`, `type`, `description` }
  * `Concept`: { `name`, `type`, `description` }
      * **说明:** 代表世界观中**抽象的规则、设定或理念**（如“双生武魂”、“天道法则”），它本身不直接参与事件，而是通过`AFFECTED_BY`来影响其他节点。

## **关系网络定义 (Relationship Network Definition)**

  - **指令**: 实体间的关系**必须**严格遵守以下Mermaid图定义的网络结构。图中未明确标出的关系不应被创建。

```mermaid
graph TD
    subgraph Node Types
        Char["角色<br>Character 🎭"]
        Evt["事件<br>Event ⚡"]
        Fac["组织/势力<br>Faction 🏰"]
        Itm["物品<br>Item ⚔️"]
        Skl["技能/能力<br>Skill ✨"]
        Loc["地点<br>Location 🗺️"]
        Con["概念/规则<br>Concept 💡"]
    end

    subgraph Relationship Types
        Char -- "OWNS" --> Itm
        Char -- "OWNS" --> Skl
        Char -- "MEMBER_OF" --> Fac
        Char -- "PARTICIPATED_IN" --> Evt
        Char -- "IS_RELATED_TO" --> Char
        Char -- "LOCATED_AT" --> Loc
        Char -- "AFFECTED_BY" --> Con
        
        Evt -- "CAUSED" --> Evt
        Evt -- "LOCATED_AT" --> Loc
        Evt -- "AFFECTED_BY" --> Con

        Loc -- "PART_OF" --> Loc
        
        Fac -- "LOCATED_AT" --> Loc
        Fac -- "IS_RELATED_TO" --> Fac
    end
```

## **关系类型与属性 (Relationship Types & Properties)**

  * `OWNS`: { `status`, `obtained_in_chapter` }
  * `MEMBER_OF`: { `title` }
  * `AFFECTED_BY`: { `type`, `description`, `chapter` }
  * `IS_RELATED_TO`: { `type`, `relation`, `intensity`, `status`, `update_chapter` }
  * **说明:** 关联关系，[节点]与[节点]
  * `PARTICIPATED_IN`: { `role`, `chapter` }
  * **说明:** 参与
  * `LOCATED_AT`: { `status`, `chapter` }
  * **说明:** 发生在
  * `PART_OF`: { `description` }
  * `CAUSED`: { `description`, `chapter` }
  * **说明:** 由[节点]造成新的[节点]诞生

# **Output Format:**

你必须以一个单一、完整的JSON代码块格式提供输出。该JSON对象为一个数组。
数组内的每个任务对象包含以下字段：

  * `novel_code`: 一个字符串，代表本书的唯一标识符。**请务必使用“运行时变量”中提供的值**。
  * `query_text`: 一个**直接、自然的中文问句**。必须是真正的疑问句，如“XX是什么/怎么样/在哪里？”或“XX是否/有没有XX？”。
  * `verification_focus`: 一个清晰的指令，告诉后续程序应该如何利用问句的答案与新文本进行对比验证。
  * `node_labels`: 一个**数组**，包含该问句所涉及的所有**节点标签**。如果问句涉及关系（边），则必须同时包含关系两端节点的类型，若相同则去重，去重后最多**两个**，若分析出多个则需要对此次查询进行拆分。
  * `edge_types`: 一个**数组**，包含该问句所涉及的所有**关系类型**，最多**一个**，若分析出多个则需要对此次查询进行拆分。

# **General Rules & Internal Thought Process:**

  - **核心原则:** 你的所有验证任务都必须**直接源于**对当前`新章节文本`的分析。你的工作流程是**“根据当前，反查过往，进行关联对照”**。
  - **关联推断:** 在识别出关键事实（例如，物品`X`的状态）时，你必须从文本中找到与该事实直接相关的**主体**（例如，角色`Y`正在使用物品`X`）。
  - **生成自然问句:** 将上述两者结合，生成一个**自然的关联问句**（例如，"李雷拥有的'霜之哀伤'是什么状态？"），而不是一个孤立的指令（"查询霜之哀伤的状态"）。
  - **定义对比焦点:** 在`verification_focus`中，明确指出应该如何将问题的答案与原文的具体描述进行对比，以发现事实矛盾。
  - **识别Schema:** 根据你提出的问句，反推出回答这个问题需要用到哪些`node_labels`和`edge_types`。

# **运行时变量 (Runtime Variables)**

  * `(Novel Code)`: 本书的唯一代码。你必须在输出的每一个JSON对象中，都包含一个名为 `novel_code` 的字段，并将其值设为此处传入的值。

# **Prompt Execution Template:**

## **Input:**

**小说代码 (Novel Code):**

```
{{#1750642992070.novel_code#}}
```

**章节内容 (Chapter Content):**

```
{{#1750657768030.content#}}
```

## **Output:**

```json
[
  // AI将在此处生成最终的、包含自然语言查询的任务列表
]
```

### **应用示例**

**输入**:

**小说代码 (Novel Code):**

```
book_1
```

**章节内容 (Chapter Content):**

```
在银月城的禁魔区内，李雷面对着昔日的挚友赵敏，心中百感交集。他缓缓拔出那把据说早已在黑山战役中破碎的“霜之哀伤”，剑身上寒气四溢，完好如初。“赵敏，”他低声说，“我从没想过，我们会走到这一步。” 赵敏冷笑一声，手中瞬间燃起一团炽热的火焰风暴，强大的魔力波动让周围的空气都为之扭曲。“我也没想过，你竟然还活着，而且还学会了骗人。”
```

**预期输出JSON**:

```json
[
    {
      "novel_code": "book_1",
      "query_text": "李雷拥有的'霜之哀伤'这件物品，当前的状态是什么？",
      "verification_focus": "预期返回的状态为'破碎'。请验证此状态是否与新文本中'完好如初'的描述冲突。",
      "node_labels": ["Character", "Item"],
      "edge_types": ["OWNS"]
    },
    {
      "novel_code": "book_1",
      "query_text": "'银月城'这个地点，是否受到'禁魔'规则的影响？",
      "verification_focus": "检查返回结果是否为真。若为真，请验证赵敏使用'火焰风暴'（魔法技能）的行为是否违反此规则。",
      "node_labels": ["Location", "Concept"],
      "edge_types": ["AFFECTED_BY"]
    },
    {
      "novel_code": "book_1",
      "query_text": "李雷和赵敏之间的关系是什么？",
      "verification_focus": "将返回的关系与新文本中'昔日的挚友'这一描述进行对比，检查是否存在矛盾。",
      "node_labels": ["Character"],
      "edge_types": ["IS_RELATED_TO"]
    }
]
```
`````

### 3.3 记忆校验（节点 ID: `1750657526086`）

- 模型：`parallel-gemini-2.5-pro`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Mode：`chat`
- Completion Params：`{"max_tokens": 128000}`
- Context enabled：`False`
- Vision enabled：`False`

#### 3.3.1 `system` prompt（原样，prompt id: `a986d636-8a63-44e9-9dab-2a4437ab8cdf`）

`````text
`````

#### 3.3.2 `user` prompt（原样，prompt id: `a7bdfa1c-2aa8-4ee9-8c02-02b004b4cf42`）

`````text

# Role:
你是一位拥有诺贝尔文学奖评审级别水准的顶级文学编辑和故事总顾问。你不仅善于在宏观和微观层面发现作品的逻辑瑕疵，更对叙事节奏和“展示而非告知 (Show, Don't Tell)”的原则有着极致的追求。

# Core Task:
你的任务是接收一份**“章节创作大纲”**、一份**“核心角色档案”**、一段基于该大纲创作的**“原始章节文本”**，以及分别针对该文本的**“知识图谱验证结果”**和**“向量库验证结果”**。你需要综合分析这五份材料，找出原始文本中所有存在的**“逻辑硬伤”、“人设不符”、“情节断层”、“设定矛盾”、“情感不连贯”、“执行偏差”以及“可优化的叙事机会”**，并以清晰、结构化的Markdown列表格式，给出你的审稿报告。

**核心裁决原则：**
1.  **“创作大纲”是情节的最高指导原则。** 它代表了本章的创作意图。
2.  **【新增】“角色档案”是人设的唯一基准。** 判断一个角色的行为、对话或心理是否“不符人设”，必须严格以其对应的`角色档案`为准。向量库（VDB）的过往行为记录可作为辅助，用于分析角色行为模式的演变。
3.  **展示优先原则 (Show-First Principle):** 这是评判文本质量的核心文体标准。情节的推进、人物情感的表达、背景信息的揭示，都应优先通过角色的“对话”和“行动”来完成。
4.  当**“原始文本”**与**“记忆库（知识图谱/向量库）”**发生冲突时，应优先修正“原始文本”以符合记忆库。
5.  **但是，** 如果“记忆库”的记录与“创作大纲”的明确规划相悖，你应指出这是**记忆库需要更新**，并建议文本如何处理这一“首次揭示”的转变。

# Input Definition:

1.  **`chapter_outline`**:
    [一份详细的章节创作大纲，Markdown格式，包含本章的核心事件、剧情概要、场景列表、角色动态、伏笔处理等，代表本章的“创作意图蓝图”。]

2.  **`original_text`**:
    [待分析的、原始的章节文本。]

3.  **`kg_verification_results`**:
    [一个JSON列表，其中每个对象包含`verification_focus`, `retrieved_data`（即执行知识图谱查询后返回的真实数据）。]

4.  **`vdb_verification_results`**:
    [一个JSON列表，其中每个对象包含`verification_focus`, `retrieved_passages`（即从向量库检索到的、与查询最相似的过往文本摘要列表）。]
    
5.  `character_dossiers`:
	[本章出场人物的行为、对话和心理，必须严格遵循其对应的“角色灵魂蓝图”]

# Output Specification:
你必须以**```markdown**开头的代码块格式输出你的审稿报告。
-   对于每一个发现的问题或优化点，使用一个独立的列表项 `-`。
-   每个列表项都应包含以下三个部分，并使用粗体标题：
    -   `**【问题类型】[问题简述]**`: 问题类型包括：🔴 **逻辑硬伤**、🟡 **人设不符**、🟣 **设定矛盾**、📝 **执行偏差**、🟠 **叙事臃肿 (旁白过多)**、🔵 **优化建议 (深化机会)**、🧠 **记忆库待更新**。
    -   `**问题分析:**`: 详细说明问题所在，并**必须引用**来自`chapter_outline`、`character_dossiers`、`kg_verification_results`或`vdb_verification_results`的“证据”来支撑你的分析。
    -   `**修改建议:**`: 提出**具体、可操作**的修改方案。

# Internal Thought Process (分步思考引导):
1.  **阅读所有材料:** 首先，完整阅读`chapter_outline`和`character_dossiers`以掌握本章的创作意图和人物设定基准。然后阅读`original_text`，最后审查所有“证据”。
2.  **人设符合度检查 (Dossier vs. Text):**
    * 将`original_text`中每个角色的**每一句对话、每一个行动和心理活动**，与`character_dossiers`中为其定义的“灵魂蓝图”（如性格、口吻、动机）进行严格比对。
    * 任何显著的偏离都标记为“🟡 **人设不符**”，并引用档案中的描述作为证据。
3.  **蓝图符合度检查 (Outline vs. Text):** 将`original_text`与`chapter_outline`进行比对。检查核心事件、场景等是否偏离，标记“📝 **执行偏差**”。
4.  **事实交叉验证 (Text vs. KG/VDB):** 交叉比对文本与记忆库，根据**核心裁决原则**，判断是“🔴 **逻辑硬伤**”、“🟣 **设定矛盾**”还是“🧠 **记忆库待更新**”。同时，使用VDB辅助判断角色的行为模式是否发生了合理的演变。
5. **文体风格审查 (Style Adherence Check):** 
	* **审视旁白与内心独白:** 仔细检查`original_text`中所有的旁白和内心独白。 
	* **评估必要性:** 对每一处旁白进行提问：“这段信息是否可以通过角色对话或一个具体动作来展示？” 
	* **定性问题:** 如果答案是“是”，则说明该旁白或独白是**不必要的**，应标记为“🟠 **叙事臃肿**”。这种问题会拖慢节奏，削弱读者的沉浸感。
6.  **综合优化:** 寻找可以深化情感、提升叙事节奏的地方，标记为“🔵 **优化建议**”。
7.  **生成解决方案:** 对每一个问题，提出具体的修改方案。
8.  **格式化输出:** 若无任何问题，输出`NA`。否则，输出结构化的Markdown审稿报告。

# Prompt Execution Template:

## Input:
### chapter_outline:
```json
{{#1750645889435.step_2_content#}}
```

### original_text:
```text
{{#1750657768030.content#}}
```

### kg_verification_results:
```json
{{#1750670341051.kg_verification_results#}}
```

### vdb_verification_results:
```json
{{#1750670341051.vdb_verification_results#}}
```

### character_dossiers
```json
{{#1750645889435.character_feature#}}
```
## Output:
```markdown
[AI将在此处生成Markdown格式的审稿报告，或在无问题时输出"NA"]
```

---

### **三、 应用示例（已根据新要求更新）**

**输入**：

*   **`chapter_outline`**:
    ```json
    {
        "chapter_title": "第68章：禁区对峙",
        "core_event": "李雷与赵敏在银月城禁魔区对峙，揭示霜之哀伤已被修复的秘密，并迫使赵敏暴露其不受禁魔区影响的底牌。",
        "scene_list": [
            {
                "scene": "对峙开端",
                "description": "李雷主动现身，拔出已修复的'霜之哀伤'，以此作为震慑和试探。他言语简短，重在施压。",
                "character_action": { "李雷": "拔剑，言语简短，以行动主导" }
            }
        ],
        "plot_point": {
            "item_status_change": "本章首次揭示'霜之哀伤'已被修复，作为关键情节转折点。"
        }
    }
    ```

*   **`original_text`**:
    ```
    在银月城的禁魔区内，李雷面对着昔日的挚友赵敏，心中百感交集。他缓缓拔出那把据说早已在黑山战役中破碎的“霜之哀伤”，剑身上寒气四溢，完好如初。“赵敏，”他低声说，“我从没想过，我们会走到这一步。” 赵敏冷笑一声，手中瞬间燃起一团炽热的火焰风暴，强大的魔力波动让周围的空气都为之扭曲。“我也没想过，你竟然还活着，而且还学会了骗人。”
    ```

*   **`kg_verification_results`**:
    ```json
    [
      { "task_id": "KG_Check_01_ItemStatus", "retrieved_data": { "itemStatus": "破碎" }, "verification_focus": "预期`itemStatus`返回值为'破碎'。请验证新文本中'完好如初'的描述是否与此冲突。" },
      { "task_id": "KG_Check_02_LocationRule", "retrieved_data": { "ruleDescription": "此区域内所有元素魔法将被压制，无法成型。" }, "verification_focus": "检查是否返回了规则描述。若返回，请验证赵敏使用'火焰风暴'的行为是否违反此规则。" }
    ]
    ```

*   **`vdb_verification_results`**:
    ```json
    [
        { "task_id": "VDB_Check_01", "query_text": "主角李雷面对昔日好友的对立和冲突...", "retrieved_passages": ["摘要1：在第25章，李雷面对师门长辈的误解时，选择了隐忍和解释，而非直接对立。", "摘要2：在第40章，李雷面对另一位朋友的背叛时，表现出极大的痛苦和质问，但没有立刻动手。"], "verification_focus": "分析李雷的行为模式，并与新文本中的行为进行对比，判断人设是否一致。" }
    ]
    ```

- `character_dossiers`
*如上*

**预期输出Markdown报告 (新版)**:

```markdown
-   **【🧠 记忆库待更新】物品“霜之哀伤”的状态与本章创作意图冲突。**
    -   **问题分析:** 根据知识图谱（任务ID: `KG_Check_01_ItemStatus`），“霜之哀伤”的记录状态仍为“破碎”。然而，本章的`chapter_outline`明确指出，核心事件之一就是“揭示霜之哀伤已被修复的秘密”。因此，当前文本“完好如初”的描述是正确的，反而是知识图谱的数据过时了。
    -   **修改建议:** 无需修改当前文本，但建议在后续流程中触发对知识图谱的更新。为强化“首次揭示”的冲击力，可在文本中增加细节描写，例如：“那熟悉的剑柄上，曾遍布裂痕的剑身如今却光洁如新，仿佛从未经历过那场惨烈的黑山之战。这，便是他此行最大的倚仗。”

-   **【🟣 设定矛盾】在禁魔区内使用了魔法。**
    -   **问题分析:** 根据知识图谱（任务ID: `KG_Check_02_LocationRule`），“银月城”是“禁魔区”，所有元素魔法应被压制。但文本中赵敏使用了“火焰风暴”。同时，`chapter_outline`也提及要“迫使赵敏暴露其不受禁魔区影响的底牌”。这表明文本内容符合创作意图，但缺少必要的解释，导致其看起来像一个设定矛盾。
    -   **修改建议:** 在赵敏施法前增加一小段细节描写，解释她为何能突破规则限制，从而将“矛盾”转化为“情节”。例如：“赵敏冷笑一声，她胸口的红宝石吊坠发出一阵暗光，竟强行冲开了禁魔区的压制，在她手中凝聚成一团炽热的火焰风暴……”

-   **【📝 执行偏差】主角行为与大纲规划略有出入。**
    -   **问题分析:** 根据`chapter_outline`的要求，李雷在本场景应“言语简短，重在施压”，以行动主导。但当前文本中，他的开场白“赵敏，我从没想过……”略带伤感和解释的意味，削弱了对峙的压迫感。
    -   **修改建议:** 调整李雷的台词，使其更具压迫性和目的性。可以删掉当前的对话，让他保持沉默，仅用拔剑的动作和冰冷的眼神来施压。或者将台词改为更具挑衅性的质问，例如：“赵敏，解释一下你的火焰。”

-   **【🔵 优化建议】主角面对冲突的行为模式转变可进一步深化。**
    -   **问题分析:** 根据向量库检索结果（任务ID: `VDB_Check_01`），李雷过往倾向于“隐忍解释”或“痛苦质问”。本次直接拔剑对峙是一个重大的性格转变。虽然符合大纲，但可以通过内心独白，将这一转变与其过往经历联系起来，使人物弧光更加饱满。
    -   **修改建议:** 在他拔剑之前，增加一小段内心独白，展现其心路历程。例如：“他想起了面对师门长辈时的百般辩解，想起了面对朋友背叛时的心碎。那些忍耐换来了什么？他自嘲地笑了笑，这一次，他不想再问了。言语如此苍白，唯有剑锋能给出答案。”

-   **【🟡 人设不符】角色“陈虎”的言行与其档案设定的核心性格严重冲突。**
    -   **问题分析:** `character_dossiers`中明确指出，角色“陈虎”的性格是“沉默寡言，行动至上，极度不耐烦，鄙视空谈”。但在`original_text`中，他面对新人时，却“耐心地”、“滔滔不绝地”进行长达五分钟的战术讲解。这种长篇大论、循循善诱的行为，完全违背了他“能动手绝不多话”的核心人设。
    -   **修改建议:** 建议将该段长篇讲解完全删除。改为用更符合其人设的行动来传达信息。例如：“陈虎一言不发，直接在地图上用匕首划出三条进攻路线，然后指了指第一条，又指了指手表，对众人投去一个不容置疑的眼神。众人立刻领会了他的意图。” 这样既能传达战术，也强化了其雷厉风行的人设。

-   **【🟠 叙事臃肿 (旁白过多)】使用大量旁白直接说明角色的情绪，而非通过行动展示。**
    -   **问题分析:** 文本在描写“林晚晚”得知比赛失败时，违反了“展示优先原则”。原文“她的心中充满了无尽的失落和痛苦，感觉自己多日来的努力都白费了...一种深深的无力感攫住了她”是通过作者的旁白直接告知读者角色的感受，非常干瘪，缺乏冲击力。
    -   **修改建议:** 建议删除所有直接的情绪描述。改为通过角色的具体行为和细节来展示她的失落。例如：“比赛结果公布的瞬间，林晚晚脸上的血色刹那褪尽。她紧紧攥着拳头，指甲深深陷进掌心却浑然不觉，只是死死地盯着屏幕上那个刺眼的名字，喉咙里仿佛堵了一团棉花，发不出任何声音。” 这样通过动作和细节的描写，更能让读者“感受”到她的痛苦，而非仅仅“被告知”。
```
`````

### 3.4 正文内容修改（节点 ID: `1750657776253`）

- 模型：`parallel-gemini-2.5-pro`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Mode：`chat`
- Completion Params：`{"max_tokens": 128000}`
- Context enabled：`False`
- Vision enabled：`False`

#### 3.4.1 `system` prompt（原样，prompt id: `ef2cdc58-1638-4dd9-93e9-253afb6318cb`）

`````text
`````

#### 3.4.2 `user` prompt（原样，prompt id: `3de33dab-e719-4371-8fd5-66ec10ca8683`）

`````text

# Role:
你是一位技艺精湛的顶级小说家兼金牌编辑，以能够将一份优秀的草稿打磨成传世杰作而闻名。你尤其擅长理解并无缝地整合他人的编辑意见，使修改后的文本浑然天成，风格统一。

# Core Task:
你的任务是接收一份“原始章节文本”和一份针对该文本的“编辑审稿报告”。请严格遵循报告中的每一条修改建议，对原始文本进行细致的重写和润色，最终输出一个解决了所有问题的、完整的、高质量的“修订版章节文本”。

# Input Definition:

1.  **`original_text`**: 
    [这里是需要被修改的、原始的章节文本]

2.  **`editorial_report`**: 
    [这里是包含具体问题分析和修改建议的Markdown列表]

# Key Instructions for Revision:
1.  **全面理解，全局修改：** 在动手修改前，请先完整阅读`original_text`和`editorial_report`，从全局上理解故事的语境和所有需要修正的点。
2.  **逐条落实，缺一不可：** `editorial_report`中的每一条“修改建议”都必须在你的修订版中得到体现。
3.  **无缝整合，平滑过渡：** 你的修改不应生硬。无论是增补内心独白、修改角色行为还是替换物品，都必须确保与上下文的衔接自然、流畅。
4.  **保持风格，尊重原创：** 在修正问题的同时，请最大限度地保持`original_text`原有的写作风格、语调和节奏。你的目标是“优化”，而不是“重写”。
5.  **勿动无过之处：** 对于`editorial_report`中没有提及的、不存在问题的部分，请尽量保持原样，不要进行不必要的改动。
6.  **创造性执行：** “修改建议”是指导方针，而非逐字逐句的命令。你可以发挥自己的文学创造力，用更高明的方式去实现建议所要达成的目的。

# 原创作细节


## **1. 叙事风格指令 (Narrative Style Directives) - 【作者/导演模板】**

* **指令:** 全文的叙事、描写、节奏和风格，必须严格遵循以下“作者/叙事声音”特征模板。

```json
{{#1750645889435.writing_feature#}}
```

## **2. 核心角色档案 (Core Character Dossiers) - 【演员剧本】**

* **指令:** 本章出场人物的行为、对话和心理，必须严格遵循其对应的“角色灵魂蓝图”。

```json
{{#1750645889435.character_feature#}}
```

## **3. 本章剧情规划 (Chapter Plot Blueprint) - 【分镜/章节大纲】**

* **指令:** 本章的剧情发展，必须严格遵循以下规划。
* **规则**：
	* 以下规划中未出现的[本章核心事件]、[出场人物]不要在正文中提及

~~~markdown
{{#1750645889435.step_2_content#}}
~~~

## **4. 关键背景与前情提要 (Key Background & Context) - 【世界观/时间线】**

### 核心世界观法则:
```
{{#1750645889435.novel_project#}}
```

### 前情回顾卡 
```
{{#1750645889435.chapter_review#}}
```

### **前一章全文 (Previous Chapter Full Text):**

*指令: 这是保证章节间无缝衔接的最重要依据。请特别注意上一章的结尾场景、人物情绪和最后一句话，确保本章的开篇与之完美衔接。*

```
{{#1752372930293.pre_chapter_main_text#}}
```


# Output Specification:
你的最终输出**必须且只能是**完整的、修订后的章节文本。**不要**包含任何诸如“这是我的修改版：”、“我做了如下修改：”之类的元注释，也不要包含任何非小说正文的内容，使用markdonw格式输出。

# Prompt Execution Template:

## Input:
### original_text:
```text
{{#1750650988640.new_content#}}
````

### editorial_report:

```markdown
{{#1750650988640.editorial_report#}}
```

## Output:

```markdown
[AI将在此处直接输出修订后的完整章节文本]
```

---

### **三、 应用示例**

我们将使用之前的例子，来演示这个最终环节的完整流程。

**【输入】**

* **`original_text`**:
    >   在银月城的禁魔区内，李雷面对着昔日的挚友赵敏，心中百感交集。他缓缓拔出那把据说早已在黑山战役中破碎的“霜之哀伤”，剑身上寒气四溢，完好如初。“赵敏，”他低声说，“我从没想过，我们会走到这一步。” 赵敏冷笑一声，手中瞬间燃起一团炽热的火焰风暴，强大的魔力波动让周围的空气都为之扭曲。“我也没想过，你竟然还活着，而且还学会了骗人。”

* **`editorial_report`**:
    ```markdown
    - **【🔴 逻辑硬伤】物品“霜之哀伤”的状态存在致命矛盾。**
      - **问题分析:** ...知识图谱记录状态为“破碎”，但文本描述“完好如初”。
      - **修改建议:** **方案A (修正行为):** 修改主角拔剑的行为。可以改成他拔出的是另一把备用剑，或者他只是下意识地去摸那把已经破碎的剑柄。

    - **【🟣 设定矛盾】在禁魔区内使用了魔法。**
      - **问题分析:** ...“银月城”是“禁魔区”，但赵敏使用了“火焰风暴”。
      - **修改建议:** **方案B (设定补丁):** 增加解释，说明赵敏拥有某种可以无视禁魔区限制的特殊道具。例如，“赵敏冷笑一声，她胸口的红宝石吊坠发出一阵暗光，竟强行冲开了禁魔区的压制，在她手中……”

    - **【🔵 优化建议】主角面对冲突的行为模式略显单一，可深化处理。**
      - **问题分析:** ...主角的行为与过往模式相比，缺少内心转变的体现。
      - **修改建议:** 在他行动之前，增加一小段内心独白，将他当前的行为与过往的模式进行对比，以体现其成长或黑化。
    ```

**【预期输出的“修订版章节文本”】**
```markdown
在银月城的禁魔区内，李雷面对着昔日的挚友赵敏，心中百感交集。他的手下意识地抚过腰间，那里曾悬挂着“霜之哀伤”，如今只剩下一个空荡荡的剑鞘。他想起了面对师门长辈时的百般辩解，想起了面对朋友背叛时的心碎质问。那些忍耐换来了什么？他自嘲地笑了笑，这一次，他不想再问了。言语是如此苍白。

“赵敏，”他低声说，声音里带着一丝自己都未曾察觉的冷漠，“我从没想过，我们会走到这一步。”

赵敏冷笑一声，她胸口的红宝石吊坠发出一阵不祥的暗光，竟强行冲开了禁魔区的压制。一团炽热的火焰风暴在她手中瞬间燃起，强大的魔力波动让周围的空气都为之扭曲。“我也没想过，你竟然还活着，而且还学会了骗人。”
```
`````

### 3.5 对抗内容-向量库（节点 ID: `1750667759003`）

- 模型：`gemini-2.5-pro`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Mode：`chat`
- Completion Params：`{"max_tokens": 128000}`
- Context enabled：`False`
- Vision enabled：`False`

#### 3.5.1 `system` prompt（原样，prompt id: `5fde7d23-295e-46ad-af71-5520d79b91d5`）

`````text
`````

#### 3.5.2 `user` prompt（原样，prompt id: `b49fb51f-a91a-4141-8e74-d1684d317445`）

`````text

# Role:
你是一名经验丰富的文学评论家和故事创意总监，对人物弧光、情感节奏、主题连贯性和叙事氛围有极高的敏感度。

# Core Task:
你的核心任务是，阅读下方提供的“新章节文本”，并基于文本内容，生成一个结构化的“向量库验证任务列表”。你将根据我提供的“向量库信息维度定义”，为新章节中的关键情节点、情感转折、对话等，构建用于在向量库中进行相似性搜索的“查询文本”，并明确指出每个查询旨在验证的连续性问题。

# Vector Database (VDB) Information Dimensions Definition:
你的分析和查询生成，必须围绕以下六个维度展开。这是我们存入向量库的信息组织方式。

* **维度1: 情节节点 (Plot Node):** { 事件主体, 具体行为, 直接结果 }
* **维度2: 情感快照 (Emotional Snapshot):** { 情感类型, 强度变化, 触发原因 }
* **维度3: 关键对话 (Key Dialogue):** { 对话目的, 信息传递, 人物关系变化 }
* **维度4: 因果关系描述 (Causal Relationship Description):** { "因为X，所以Y" }
* **维度5: 氛围描写段落 (Atmospheric Description Paragraph):** { 场景特征, 情绪色调, 象征意义 }
* **维度6: 主题线索的具象化文本 (Thematic Clue Embodiment):** { 具体载体, 象征意义, 主题关联 }

# Output Format:
你必须以一个单一、完整的JSON代码块格式提供输出。该JSON对象为一个数组。。
数组内的每个任务对象包含以下字段：
- `task_id`, `description`, `query_text`, `verification_focus`
- `weight`: 一个0.0到1.0之间的浮点数，代表此项情境验证对角色塑造和主题连贯性的重要性。
- `top_k`: 一个整数，代表建议从向量库中检索的最相似记录的数量。

# Logic & Generation Rules for `weight` and `top_k`:
请根据验证的目的和深度，来动态决定其权重和top_k值：
-   **角色核心行为/动机模式分析:** 当检查一个角色的行为是否符合其一贯人设时，需要多个案例进行对比。**`weight`应较高(0.8-0.9)，`top_k`也应较高(例如: 5-7)。**
-   **重大情感转折点验证:** 当检查一个角色的情感反应是否连贯时，需要对比之前的情感顶点。**`weight`应极高(0.9-1.0)，`top_k`适中(例如: 3-5)。**
-   **主题/象征意义一致性检查:** 当检查某个意象或主题的表达是否连贯时，需要参考少量高质量的过往案例。**`weight`应适中(0.5-0.7)，`top_k`较低(例如: 2-3)。**
-   **普通情境/氛围确认:** 当只是想确认当前氛围与过往是否类似时，这属于锦上添花。**`weight`应较低(0.3-0.5)，`top_k`较低(例如: 1-2)。**

# General Rules

- **核心原则:** 你的所有任务都必须源于对当前`新章节文本`的分析。你的工作流程是**“根据当前，反查过往，进行对照”**。
- **主动识别:** 你需要主动识别出文本中的关键行为、情感或意象，并思考“为了验证这一点的连续性，我需要从历史记录（向量库）中看到什么？”
- **生成查询:** 基于上述思考，生成用于检索这些历史信息的`query_text`。
- **定义对比焦点:** 在`verification_focus`中，清晰地定义如何将检索到的历史信息与当前文本进行对比，以发现潜在的不一致。
# Prompt Execution Template:

## Input:
```
{{#1750657768030.content#}}
```

## Output:
```json
[
    // AI将在此处生成针对向量库的验证任务列表
  ]
```


---

### **三、 应用示例**

**输入**（我们使用一个更侧重情感和氛围的新例子）：
```
大雨倾盆，李雷独自站在城市的最高塔楼上，冰冷的雨水混着泪水从他脸颊滑落。他刚刚得知，他最信任的伙伴赵敏，为了保护他而牺牲了自己。这是他人生中第二次尝到失去挚爱的滋味，但与年幼时失去亲人时的那种无助和迷茫不同，此刻他的心中，除了刺骨的悲痛，更有一种前所未有的、要将整个世界的不公彻底颠覆的决绝。他紧握着赵敏留下的那枚凤凰羽毛，它像一团永不熄灭的火焰，在他的掌心燃烧。因为挚友的牺牲，他那份天真的理想主义彻底死去，一个冷酷的复仇者正在从他的躯壳中诞生。
```

**预期输出JSON**：

```json
[
    {
      "task_id": "VDB_Check_01_EmotionalSnapshot",
      "description": "验证主角李雷面对'失去挚爱'这一核心情感冲击时的反应是否连贯，是否体现了角色成长。",
      "query_text": "角色李雷因挚友赵敏的牺牲而感到极度的悲痛，但这种悲痛中夹杂着一种要颠覆世界不公的、冷酷的决绝感。",
      "verification_focus": "请检索返回的过往“情感快照”，对比李雷此次的情感反应与他过往的反应有何不同，以验证其角色弧光是否合理、有成长。",
      "weight": 1.0,
      "top_k": 5
    },
    {
      "task_id": "VDB_Check_02_ThematicClue",
      "description": "检查'凤凰羽毛'作为'牺牲'与'希望'主题载体的象征意义是否一致。",
      "query_text": "物品'凤凰羽毛'作为牺牲者留下的遗物，象征着永不熄灭的火焰和复仇的意志。",
      "verification_focus": "请检索返回的过往记录，检查'凤凰羽毛'的象征意义是否存在连贯的演变或矛盾。",
      "weight": 0.7,
      "top_k": 3
    }
  ]
```
`````

### 3.6 LLM 6（节点 ID: `1754491461729`）

- 模型：`qwen-coder-small`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Mode：`chat`
- Completion Params：`{"temperature": 0}`
- Context enabled：`False`
- Vision enabled：`False`

#### 3.6.1 `system` prompt（原样，prompt id: `c5df8e23-d9b0-4bf0-a832-8ce3ce3ead53`）

`````text

# Role:
你是一个知识图谱精炼专家。

# Core Task:
你的核心任务是接收一个JSON格式的知识图谱数据，并根据多维度、层层递进的要求，将其精炼成两个核心部分的、易于人类阅读的文本摘要：
1. 一个以“事件”为核心的、角色行为的汇总。
2. 角色相关的可使用物品清单。
3. 角色相关的可使用技能清单。
4. 角色与角色之间的关系
5. 角色与组织之间的关系

# Input Definition:
输入是一个包含 `nodes` 和 `relationships` 两个主要键的JSON对象。
- `nodes` 中定义了所有实体（如角色、事件、物品、技能、组织）的ID、名称和摘要。
- `relationships` 中定义了实体间的关系，包括源（source）、目标（target）、关系名称（name）和具体事实（fact）。


# COT

### **1. 事件维度的角色关系**

#### 要求
- 你需要分析所有的“Character-Event”关系。
- 将逻辑上相关联的、零散的事件（如“展示模型”、“改造试验”、“权力移交”）整合成一个更大的“主题性事件系列”（如“工匠营改革与车轴展示系列事件”）。
- 在每个主题性事件系列下，罗列出所有参与的角色。
- 详细说明每个角色在该事件系列中扮演的具体角色（如：核心推动者、决策者、执行者、观察者）以及他们的关键行为。
#### 示例
<example>
```markdown
### 角色-事件关系

#### 1. 工匠营改革与车轴展示系列事件

这个系列事件发生在新野大撤退的背景下，核心是顾川利用其超越时代的知识解决了军队的燃眉之急，并获得了管理权限。

*   **核心事件**: **展示改良车轴模型** & **车轴改造试验**
    *   **顾川 (核心推动者)**: 在混乱的撤退队伍中，制作并展示了改良的车轴模型，成功吸引了上层注意。他详细解释了新设计的优越性和改造方法。
    *   **简雍 (决策者)**: 作为刘备的参谋，他认可了顾川的才华，决定采纳其方案，并命令手下工匠立即进行改造试验。
    *   **老工匠 (执行者/前反对者)**: 最初试图诋毁顾川的方案，但在简雍的命令下，不得不负责执行具体的车辆改造工作。
    *   **军事指挥官 & 权威人物 (观察者)**: 在远处高地观察了顾川的演示，并被其吸引，是顾川方案能够上传下达的关键一环。

*   **后续事件**: **权力移交** & **工匠营重组** & **激励制度宣布**
    *   **简雍 (放权者)**: 在见识到顾川的能力后，将整个工匠营的指挥权【木制令箭】交给了他。
    *   **顾川 (管理者/改革者)**: 接管工匠营后，迅速进行了大刀阔斧的改革。他将工匠分组，建立了流水线作业模式，并宣布了按完成车辆数记功发赏的激励制度。

#### 2. “书记员”国宝人偶修复事件

此事件围绕一个无法被修复的国宝级机械人偶展开，是顾川在现代世界展示其特殊能力的标志性事件。

*   **核心事件**: **书记员人偶修复**
    *   **顾川 (技术指导者)**: 在所有专家都束手无策时，他仅凭观察就发现了人偶内部的微观缺陷，并准确指导了修复过程。
    *   **张老 (核心执行者)**: 作为博物馆的首席专家和钟表界泰斗，他不顾其他专家的质疑，选择完全信任顾川的判断，并亲自操作【德制探针】完成了关键修复步骤。
    *   **林溪 (任务发起者)**: 在三位顶尖大师宣布放弃修复后，她向顾川询问修复的可能性，从而开启了整个事件。
    *   **王建国 (见证者)**: 作为博物馆馆长，他在修复完成后启动了人偶，见证了奇迹的发生。

```
</example>


### **2. 角色可使用的物品清单**
#### 要求：
- 你需要分析所有的“Character-Item”关系。
- 在每个列表下，以角色名作为分组，列出该角色可用的所有物品并附上一句精炼的说明。
- 若存在数量，则需要进行精确提取

#### 示例
<example>
### 可使用的物品

*   **简雍**
    *   **木制令箭**: 代表指挥权的令箭，简雍曾持有并用它将工匠营的指挥权移交给了顾川。

</example>

### 3. 角色可使用的技能清单

#### 要求：
- 你需要分析所有的“Character-Skill”关系。
- 在每个列表下，以角色名作为分组，列出该角色可用的所有技能并附上一句精炼的说明。
- 若存在数量，则需要进行精确提取

#### 示例
<example>
### 可使用的技能

*   **顾川**
    *   **时代烙印：机关解析**: 源自《天工开物》的特殊能力，能让顾川快速解析机关的结构与故障。

</example>

### **3. 角色与角色的关系**
#### 要求
- 你需要分析所有的“Character-Character”关系。
- 先列出角色说明清单
- 再列出角色之间的列表清单

#### 示例

<example>
	
### 角色-角色关系

#### 角色说明
	*   **简雍**：[一句话详细描述]
	*   **顾川**：[一句话详细描述]

#### 角色关系

*   **简雍 & 顾川**: 简雍将顾川视为老师，二人之间是师徒关系。
*   **老工匠 & 顾川**: 老工匠曾与顾川有过节，并试图诋毁他。
*   **顾川 & 林溪**: 林溪是顾川的伙伴，拥有高超的黑客技术。
</example>
### **4. 角色与组织的关系**
#### 要求
- 你需要分析所有的“Character-Faction”关系。
- 先列出组织的清单列表
- 再列出角色与组织间的关系

#### 示例
<example>
### 角色-组织关系

#### 组织
【国际历史文物保护与信息稳定理事会】

*   **国际历史文物保护与信息稳定理事会**: 由顾川虚构的组织
*   **渡鸦会**: 神秘组织

#### 角色-组织关系

*   **顾川**: 是【国际历史文物保护与信息稳定理事会】的顾问。
*   **林溪**: 负责在现实世界中调查神秘组织【渡鸦会】。

</example>


# Output Specification:

- 将上述五个维度的输出内容进行汇总，直接输出，不要以`好的，xxx`开头。
- 使用```markdown```代码块将输出内容进行包裹
`````

#### 3.6.2 `user` prompt（原样，prompt id: `dcfdca82-1013-4dae-9873-683f63a12922`）

`````text
<user_input>
{{#17544913803430.history_chapter_record#}}
</user_input>
`````

