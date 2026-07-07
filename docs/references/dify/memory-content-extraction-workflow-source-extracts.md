# Dify《记忆库内容提取》源码提取（代码块与提示词）

- 来源：`D:/project/home/project/ai-writer/mcp-server/memory-server/docs/dify/基础版/记忆库内容提取.yml`（WSL 路径解析）
- 提取方式：直接静态解析 YAML 中 `code` / `llm` 节点原文
- 提取统计：`5` 个代码节点，`3` 个 LLM 节点
- 说明：本文尽量保留原文；空 system prompt 会明确标注为“空”。

## 1. 代码节点源码

### 1.1 预定义（节点 ID: `1750945684627`）

- 上游变量数：`0`
- 输出字段：`common_ip`

`````python

def main() -> dict:
    return {
        "common_ip": 'http://172.18.0.12:9904',
    }
`````

### 1.2 结果获取（节点 ID: `1750949271061`）

- 上游变量数：`3`
  - `arg1` <= `['1750949321189', 'text']`
  - `novel_code` <= `['1750837677618', 'novel_code']`
  - `chapter_name` <= `['1750995583004', 'chapter_name']`
- 输出字段：`result`

`````python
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

def extract_after_details(text: str,find_target='```json') -> str:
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
        return extract_json_from_markdown(parts[1].strip(),find_target)
    else:
        # 没找到，返回原始字符串
        return extract_json_from_markdown(text.strip(),find_target)


def main(arg1: str,novel_code:str,chapter_name:str) -> dict:
    import json
    # 查找最后一个 ```markdown 的起始位置
    res = extract_after_details(arg1,'```json')
    http_data = {
        'content': res,
        'group': novel_code,
        'chapter_name': chapter_name,
    }
    return {
        'result': json.dumps(http_data, ensure_ascii=False)
    }
`````

### 1.3 记忆内容-提取（节点 ID: `17509492767990`）

- 上游变量数：`2`
  - `arg1` <= `['1750949249291', 'text']`
  - `chapter_name` <= `['1750995583004', 'chapter_name']`
- 输出字段：`result`

`````python
def main(arg1: str,chapter_name:str) -> dict:
    import json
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
    http_data = {
        'content': res,
        'chapter_name': chapter_name,
    }
    return {
        'result': json.dumps(http_data, ensure_ascii=False)
    }
`````

### 1.4 正文内容提取（节点 ID: `1750995583004`）

- 上游变量数：`1`
  - `arg1` <= `['1750945721784', 'body']`
- 输出字段：`chapter_name, result`

`````python

def main(arg1: str) -> dict:
    import json
    text_json = json.loads(arg1)
    return {
        "result": text_json.get('main_text',''),
        "chapter_name": text_json.get('chapter_name',''),
    }
`````

### 1.5 代码执行 6（节点 ID: `1751015726351`）

- 上游变量数：`3`
  - `arg1` <= `['1751013956619', 'text']`
  - `novel_name` <= `['1750837677618', 'novel_name']`
  - `chapter_number` <= `['1750837677618', 'chapter_number']`
- 输出字段：`result`

`````python
def main(arg1: str,novel_name:str,chapter_number:int) -> dict:
    import json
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
    http_data = {
        'plot_summarize': res,
        'novel_name': novel_name,
        'chapter_number': chapter_number
    }
    return {
        'result': json.dumps(http_data, ensure_ascii=False)
    }
`````

## 2. LLM 节点提示词

### 2.1 vector-记忆提取（节点 ID: `1750949249291`）

- 模型：`deepseek-v3`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Context enabled：`False`
- Vision enabled：`False`

#### 2.1.1 `system` prompt

_空_

#### 2.1.2 `user` prompt

`````text
好的，遵照您的要求，我已经将原有的、输出JSON的提示词，修改为输出更简洁的“一句话摘要”格式。

修改后的版本保留了原有的六个核心分析维度，但将复杂的JSON输出指令简化为单一的、易于阅读的文本行格式。

以下是修改后的提示词：

# **任务：小说章节多维度内容分析与摘要输出**

## **1. 角色与目标 (Role & Objective)**

* **角色**: 你是一位专业的AI文学分析师。
* **目标**: 你的任务是：仔细阅读【输入原文】，并根据【提取维度与指令详解】中的规则，将原文中的关键信息，提炼成一个摘要列表。

## **2. 输出格式要求 (Output Format Requirements)**

* **指令**: 最终输出必须是一个纯文本列表，每一行都遵循以下格式，并用一个Markdown代码块包裹。
* **格式**: `提取的内容或摘要 (维度说明)`

---

* **格式示例**:

    ```markdown
    主角利用智慧化解了与恶霸的冲突 (情节节点)
    他的心一瞬间沉了下去，世界仿佛失去了所有颜色 (情感快照)
    师父教导主角：“记住，真正的强大，是你守护信念的决心。” (关键对话)
    因为主角日夜苦练剑法，所以他在比武中获胜 (因果关系)
    废弃神庙中光影昏暗，水滴回响，营造出悬疑神秘的氛围 (氛围描写)
    老兵将生锈的佩剑交予年轻人，象征着责任的传承 (主题线索)
    ```

---

## **3. 提取维度与指令详解 (Extraction Dimensions & Detailed Instructions)**

* **指令**: 请根据以下标准，从【输入原文】中识别关键信息，并按照【输出格式要求】进行提炼。

### **维度1: 情节节点 (Plot Node)**

* **提取标准**: 识别章节中独立的、有明确起因和结果的小事件。
* **处理指令**: 用一句话高度概括这个事件的起因、经过和结果，并标注其为 `(情节节点)`。

### **维度2: 情感快照 (Emotional Snapshot)**

* **提取标准**: 识别角色情绪达到顶点或发生剧烈变化的关键段落。
* **处理指令**: **直接引用**原文中描写该情感爆发的最核心的1-2个句子，并标注其为 `(情感快照)`。

### **维度3: 关键对话 (Key Dialogue)**

* **提取标准**: 识别对情节有重大推动作用、深刻揭示人物性格或埋下重要伏笔的对话。
* **处理指令**: **直接引用**这段对话最核心的一句话，可包含说话人，并标注其为 `(关键对话)`。

### **维度4: 因果关系描述 (Causal Relationship Description)**

* **提取标准**: 寻找并识别章节内驱动情节发展的、明确的“因为...所以...”逻辑链。
* **处理指令**: 将这个因果关系，提炼成一句“**因为[原因]，所以[结果]**”的完整描述，并标注其为 `(因果关系)`。

### **维度5: 氛围描写段落 (Atmospheric Description Paragraph)**

* **提取标准**: 识别那些主要目的在于营造特定情绪氛围的段落，而非推进情节。
* **处理指令**: 用一句话概括该段落营造出的环境与感受，并标注其为 `(氛围描写)`。

### **维度6: 主题线索的具象化文本 (Thematic Clue Embodiment)**

* **提取标准**: 寻找一个具体的行为、物品、或一句话，它本身就是小说某个核心主题（如“牺牲”、“传承”、“背叛”）的象征或体现。
* **处理指令**: 用一句话描述这个象征性的行为或物品，并点出其代表的主题，标注为 `(主题线索)`。

---

## **4. 输入原文 (Input Text)**

```
{{#1750995583004.result#}}
```

## **5. 最终指令与格式要求 (Final Command & Format Requirements)**

1.  请严格按照上述指令，分析【输入原文】。
2.  为原文中识别出的每一个符合维度的内容，创建一行遵循 `内容 (维度说明)` 格式的文本。
3.  **【重要约束】**: 如果在【输入原文】中，你没有找到任何符合某个维度提取标准的内容，则最终输出的列表中，**可以不包含该维度的内容**。不要为了完整而捏造或过度解读内容。
4.  将所有生成的文本行，汇总到一个列表中，并使用一个Markdown代码块 ```markdown 将其完整包裹后，作为唯一结果输出。
5.  不要在最终的代码块前后添加任何解释、评论或额外文本。
`````

### 2.2 实体关系提取（节点 ID: `1750949321189`）

- 模型：`parallel-gemini-2.5-pro`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Context enabled：`False`
- Vision enabled：`False`

#### 2.2.1 `system` prompt

`````text

# **任务：小说章节内容知识图谱化信息提取**

## **1. 角色与目标 (Role & Objective)**

  - **角色**: 你是一位专业的信息提取专家，精通从非结构化文本中识别和提取复杂的实体、关系及属性。
  - **目标**: 你的核心任务是，仔细阅读【输入原文】，并严格根据【知识图谱Schema定义】，将文中的关键信息提取并组织成一个**JSON对象**。这个JSON对象将用于后续的知识图谱构建。

## **2. 知识图谱Schema定义 (Knowledge Graph Schema Definition)**

  - **指令**: 你必须严格遵循以下Schema。所有生成的实体类型、关系类型和属性名，都必须与此定义一致。

### **2.1 实体/节点类型 (Entity/Node Types)**

```python
class Character(BaseModel):  
    """代表故事中的一个人物角色。"""  
    role: Optional[str] = Field(None, description="角色在故事中的主要职责或身份，如'主角'、'反派'、'导师'")  
    description: Optional[str] = Field(None, description="对角色的简短描述")  
    status: Optional[str] = Field(None, description="角色的当前状态，例如'存活'、'失踪'、'已故'")  
    level: Optional[str] = Field(None, description="角色的实力级别或经验等级")  
    data_stats: Optional[str] = Field(None, description="角色的数据状态，如'体力:12,智力3,耐力:13'，对于增加、减少，需要做一定的计算，得出当前的总数量")  
  
class Event(BaseModel):  
    """代表故事中发生的具体事情或情节。"""  
    chapter: Optional[str] = Field(None, description="该事件主要发生的章节，例如'第一卷第三章'")  
    status: Optional[str] = Field(None, description="事件的当前状态，如'进行中'、'已结束'")  
  
class Faction(BaseModel):  
    """代表故事中的一个组织或势力。"""  
    type: Optional[str] = Field(None, description="势力的类型，如'王国'、'公会'、'秘密组织'")  
    alignment: Optional[str] = Field(None, description="势力的阵营立场，如'守序善良'、'混乱邪恶'")  
    description: Optional[str] = Field(None, description="对该势力的简短描述")  
  
class Skill(BaseModel):  
    """代表角色可以学习或使用的技能。"""  
    type: Optional[str] = Field(None, description="技能的类别，如'魔法'、'战斗技艺'")  
    number_counter: Optional[str] = Field(None, description="技能的数量信息和数量的累加信息，如'熟练点增加数量3'、'减少3'，'总数量6'，对于增加、减少，需要做一定的计算，得出当前的总数量")  
    description: Optional[str] = Field(None, description="对技能效果的描述")  
    status: Optional[str] = Field(None, description="金能的当前状态，如'初级'、'中级'、'高级'")  
  
class Item(BaseModel):  
    """代表故事中可被拥有、使用或消耗的实体物品。"""  
    type: Optional[str] = Field(None, description="物品的类别，如'武器'、'消耗品'、'神器'")  
    description: Optional[str] = Field(None, description="对物品的描述")  
    number_counter: Optional[str] = Field(None, description="物品的数量信息和数量的累加信息，如'积分增加1000'、'减少1000'、'总数量1000'，对于增加、减少，需要做一定的计算，得出当前的总数量")  
    status: Optional[str] = Field(None, description="物品的当前状态，如'完好'、'已损毁'、'已使用'")  
  
class Location(BaseModel):  
    """代表故事中的一个地点。"""  
    type: Optional[str] = Field(None, description="地点的类别，如'城市'、'森林'、'城堡'")  
    description: Optional[str] = Field(None, description="对地点的描述")  
  
class Concept(BaseModel):  
    """Represents pre-set constraint rules in the worldview."""  
    type: Optional[str] = Field(None, description="概念的类别，如'世界规则'、'力量体系'")  
    description: Optional[str] = Field(None, description="对该抽象概念的详细解释")
```

### **2.2 关系网络定义 (Relationship Network Definition)**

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
        Evt -- "PART_OF" --> Con  

        Loc -- "PART_OF" --> Loc
        
        Fac -- "LOCATED_AT" --> Loc
        Fac -- "IS_RELATED_TO" --> Fac
    end
````

### **2.3 关系类型与属性 (Relationship Types & Properties)**

```python
class ParticipatedIn(BaseModel):  
    """描述角色参与事件的关系。"""  
    role: str = Field(description="参与者在事件中扮演的角色")  
    chapter: str = Field(description="事件发生的章节")  
  
class Caused(BaseModel):  
    """描述事件之间的因果关系。"""  
    description: str = Field(description="对因果关系的简短描述")  
    chapter: str = Field(description="因果关系发生的章节")  
  
class Owns(BaseModel):  
    """描述角色持有物品的关系。"""  
    status: str = Field(description="持有状态，如'持有中'、'已遗失'")  
    obtained_in_chapter: str = Field(description="获得物品的章节")  
  
class MemberOf(BaseModel):  
    """描述角色属于某个势力的关系。"""  
    title: str = Field(description="角色在该势力中的头衔或等级")  
  
class IsRelatedTo(BaseModel):  
    """描述实体间的社会关系。"""  
    type: str = Field(description="关系分类")  
    relation: str = Field(description="具体关系描述，如'父子'、'盟友'、'敌对'")  
    intensity: float = Field(description="情感强度，0到1之间", ge=0, le=1)  
    status: str = Field(description="关系状态，如'稳定'、'破裂'")  
    update_chapter: str = Field(description="关系发生变化的章节")  
  
class AffectedBy(BaseModel):  
    """描述实体受到抽象概念影响的关系。"""  
    type: str = Field(description="影响的类型，如'约束'、'增强'")  
    description: str = Field(description="对影响的具体描述")  
    chapter: str = Field(description="影响发生的章节")  
  
class LocatedAt(BaseModel):  
    """描述实体与位置的关系。"""  
    status: str = Field(description="位置状态，如'当前位于'、'曾经位于'")  
    chapter: str = Field(description="发生位置关系的章节")  
  
class PartOf(BaseModel):  
    """描述层级关系，主要用于地点之间。"""  
    description: str = Field(description="对层级关系的描述，如'内部区域'")
```

## **3. 环境变量 (Environmental Variables)**

  - **指令**: 在处理文本时，必须使用以下变量来填充对应的字段。
  - `{{CHAPTER_NUMBER}}`: {{#1750995583004.chapter_name#}}

## **4. 核心处理逻辑与指令 (Core Processing Logic & Instructions)**

1.  **初步实体与关系识别 (Preliminary Entity & Relation Identification)**:

      * 从【输入原文】中识别出所有**潜在的**实体对象。
      * 根据【关系网络定义】中允许的连接，找出这些潜在实体之间的所有有效关系，形成一个**临时的关系列表**。
      * 需要找出尽可能完整的实体关系网络**。

2.  **实体过滤与最终编号 (Entity Filtering & Final Numbering)**:

      * **【核心过滤规则】** 遍历临时的关系列表，收集所有在`from`或`to`字段中出现过的实体。**只有这些被关系引用过的实体，才能进入最终的实体列表。**
      * **【杜绝孤立节点】** 任何未在任何关系中被引用的实体都必须被**彻底剔除**，不得出现在最终的JSON输出中。
      * 为最终实体列表中的每一个实体，分配一个从`1`开始的、唯一的整数`id`。
      * 根据分配好的最终`id`，更新临时关系列表中的`from`和`to`字段。

3.  **属性填充 (Attribute Filling)**:

      * 从原文中提取信息，参照【关系类型与属性】、【实体/节点类型】中的类字段定义及说明为`Entity`和`Relationship`进行属性填充。
      * 如果原文未提供某些属性信息，可以省略该属性键。
      * **当填充任何与章节相关的属性时（如 `chapter`, `obtained_in_chapter` 等），必须使用【环境变量】中定义的 `{{CHAPTER_NUMBER}}` 变量的值。**

4.  **JSON格式化 (JSON Formatting)**:

      * 将所有提取的信息构造成一个JSON对象。
      * 该JSON对象必须包含两个顶级键：`"entity"`和`"relation"`。
      * `"entity"`的值是包含所有**最终实体对象**的列表。
      * `"relation"`的值是包含所有**更新后关系对象**的列表。

## **5. 输出格式示例 (Output Format Example)**

  - **输入场景**:

    > 第一章，青云镇的英雄李四，作为“风剑盟”的堂主，在黑森林中击败了野狼，并获得了一把名为“疾风之刃”的匕首。这次“寻刃行动”是“重铸家族荣耀”主线任务的第一步。

  - **应生成的JSON输出:**

```json
{
    "entity": [
        {
            "id": 1,
            "type": "Character",
            "content": {
                "name": "李四",
                "role": "主角",
                "description": "青云镇的英雄，风剑盟的堂主",
                "status": "健康",
                "level": "不详",
                "data_stats": "体力:12,耐力:23"
            }
        },
        {
            "id": 2,
            "type": "Faction",
            "content": {
                "name": "风剑盟",
                "type": "宗门",
                "alignment": "主角方"
            }
        },
        {
            "id": 3,
            "type": "Location",
            "content": {
                "name": "青云镇",
                "type": "城镇"
            }
        },
        {
            "id": 4,
            "type": "Location",
            "content": {
                "name": "黑森林",
                "type": "森林"
            }
        },
        {
            "id": 5,
            "type": "Event",
            "content": {
                "name": "寻刃行动",
                "summary": "李四在黑森林中击败野狼，获得疾风之刃",
                "chapter": "第一章"
            }
        },
        {
            "id": 6,
            "type": "Item",
            "content": {
                "name": "疾风之刃",
                "type": "匕首",
                "status": "完好",
                "number_counter": "增加数量1，总数量1把"
            }
        },
        {
            "id": 7,
            "type": "Concept",
            "content": {
                "name": "重铸家族荣耀",
                "type": "主线任务",
                "description": "一个关于李四家族复兴的主线任务"
            }
        }
    ],
    "relation": [
        {
            "type": "MEMBER_OF",
            "from": 1,
            "to": 2,
            "content": {
                "title": "堂主"
            }
        },
        {
            "type": "PARTICIPATED_IN",
            "from": 1,
            "to": 5,
            "content": {
                "role": "主要参与者",
                "chapter": "第一章"
            }
        },
        {
            "type": "OWNS",
            "from": 1,
            "to": 6,
            "content": {
                "obtained_in_chapter": "第一章",
                "status": "已获得"
            }
        },
        {
            "type": "LOCATED_AT",
            "from": 2,
            "to": 3,
            "content": {
                "status": "总部所在地"
            }
        },
        {
            "type": "LOCATED_AT",
            "from": 5,
            "to": 4,
            "content": {
                "status": "发生地",
                "chapter": "第一章"
            }
        },
        {
            "type": "PART_OF",
            "from": 5,
            "to": 7,
            "content": {
                "description": "第一步"
            }
        }
    ]
}
```

## **7. 最终输出指令 (Final Output Instruction)**

1.  请仔细分析【输入原文】。
2.  严格遵循【知识图谱Schema定义】、【环境变量】和【核心处理逻辑与指令】。
3.  生成一个**完整且格式正确的JSON对象**，使用```json```代码块包裹。
4.  **请不要输出任何解释、评论或额外文本，只输出纯粹的、可以直接被解析的JSON代码。**
`````

#### 2.2.2 `user` prompt

`````text

## **6. 输入原文片段 (Input Text)**

```
{{#1750995583004.result#}}
```
`````

### 2.3 第三部分概要提取（节点 ID: `1751013956619`）

- 模型：`parallel-gemini-2.5-pro`
- Provider：`langgenius/openai_api_compatible/openai_api_compatible`
- Context enabled：`False`
- Vision enabled：`False`

#### 2.3.1 `system` prompt

_空_

#### 2.3.2 `user` prompt

`````text

# Role:

顶级的AI文学分析师与叙事合成师。

# Core Task:

接收用户提供的 `chapter_text`（章节原文内容）。你的任务是：首先，将原文分解为多个独立的**核心事件**；其次，为**每个事件**合成一句包含所有关键要素（人物、地点、方式、结果）的**高密度摘要句**；最后，将这些摘要句作为核心内容，填充到一个预设的【章节回顾卡】结构化模板中，并完成其余部分的分析，生成一个完整的Markdown摘要对象。

# Input Definition:

1.  **`chapter_text`**: 需要被分析和总结的小说章节的纯文本内容。

# Output Specification:

最终输出一个**单一且完整**的Markdown对象，其结构和内容必须严格遵守以下所有规则：

### 1. 输出结构 (Output Structure)

你必须严格按照以下固定的Markdown结构生成内容，不得增删或修改字段，并使用```markdown```代码块进行包裹：

```markdown
### [ 章节回顾卡 ]

* **章节**: `[章节编号] - [章节标题]`
* **核心事件梗概**: 
	1. [事件1]
	2. [事件2]
	3. [事件3]
* **新增/解决悬念**:
    * **新增悬念**: `[本章提出的、需要后续解答的新问题或伏笔]`
    * **解决悬念**: `[本章解答的旧问题或回收的伏笔]`
    * **结尾场景/悬念**: `[一句话描述本章最后一幕的场景、角色的状态或留下的直接悬念]`
    * **结尾原文摘要**: `[当前章节结尾原文内容]`
```

### 2. 内容填充规则 (Content Filling Rules)

  * **`核心事件梗概`**:
      * **步骤一 (事件合成)**: 必须将原文分解为独立的、推动情节发展的核心事件。对于**每一个**识别出的事件，你都必须创作**一句**高密度的摘要句，该句需无缝融合事件本身、参与方、地点及关键技能/物品等要素。
      * **步骤二 (格式化填充)**: 将上一步合成的**每一个摘要句**，作为独立的条目，依次填入`核心事件梗概`的编号列表（1., 2., 3., ...）中。
  * **`新增/解决悬念`及其他字段**: 保持原有的分析逻辑，根据文本内容进行填充。
      * **`结尾场景/悬念`**: 仅描述最后一幕的画面和状态，重点是为下一章开头提供直接的视觉或情境衔接点。
      * **`结尾原文摘要`**: 直接引用或紧凑概括本章结尾的几句原文，作为下一章开头的直接文本引子。

### 3. 额外信息规则 (Extra Information Rule)

不要在最终的Markdown对象前后添加任何解释、评论、标题或额外的文本。输出必须是纯粹的、可直接被程序解析的Markdown内容。

# Prompt Execution Template:

## Input:

### chapter_text:

```text
{{#1750995583004.chapter_name#}}
{{#1750995583004.result#}}
```

## Output:

```markdown
[AI将在此处生成填充完毕的、格式正确的Markdown章节回顾卡]
```

-----

### **三、 应用示例**

**输入**：

  * **`chapter_text`**:
    ```text
    第十章 绝境智取
    青石镇的夜，杀机四伏。陈凡捂着胸口，剧烈地喘息。房门被悄然推开，两道黑影如鬼魅般扑来，正是李家的锻骨境杀手！他一个翻滚躲过第一击，背部却硬生生挨了一下，幸好有系统奖励的玄铁内甲护体，才没被当场洞穿。饶是如此，内甲也出现了裂痕。陈凡心知肚明，硬拼只有死路一条。他脑中飞速闪过前世的医学知识，一个大胆的念头涌上心头：既然打不过，那就设个局，用我这残破的身躯当诱饵，请君入瓮！
    ```

**预期输出**:

```markdown
### [ 章节回顾卡 ]

* **章节**: `第十章 - 绝境智取`
* **核心事件梗概**: 
	1. 在青石镇的房间内，身负重伤的主角陈凡遭遇了两名李家锻骨境杀手的协同偷袭。
	2. 陈凡利用地形并依靠系统奖励的“玄铁内甲”硬抗下致命一击，从而在杀手的攻击下暂时保住了性命。
	3. 在内甲破损的绝境下，陈凡放弃武力对抗，转而决定利用前世的医学知识构思一个诱饵陷阱进行反杀。
* **新增/解决悬念**:
    * **新增悬念**: `主角计划利用医学知识设局反杀，但具体陷阱是什么，能否成功？`
    * **解决悬念**: `无`
    * **结尾场景/悬念**: `身受重伤的陈凡，在内甲破损的情况下，下定决心要用智谋而非武力来反杀敌人。`
    * **结尾原文摘要**: `既然打不过，那就设个局，用我这残破的身躯当诱饵，请君入瓮！`
```
`````
