from typing import Annotated, Any, Dict, Optional, Type

from pydantic import BaseModel, BeforeValidator, Field


def _coerce_str(value: Any) -> str:
    """LLM/JSON often emits chapter numbers as int; Graphiti entity models require str."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (int, float)):
        return str(value)
    return str(value)


def _coerce_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = _coerce_str(value)
    return text if text != "" else None


StrCoerced = Annotated[str, BeforeValidator(_coerce_str)]
OptionalStrCoerced = Annotated[Optional[str], BeforeValidator(_coerce_optional_str)]


class ParticipatedIn(BaseModel):
    role: StrCoerced = Field(description="参与者在事件中扮演的角色")
    chapter: StrCoerced = Field(description="事件发生的章节")


class Caused(BaseModel):
    description: StrCoerced = Field(description="对因果关系的简短描述")
    chapter: StrCoerced = Field(description="因果关系发生的章节")


class Owns(BaseModel):
    status: StrCoerced = Field(description="持有状态，如'持有中'、'已遗失'")
    obtained_in_chapter: StrCoerced = Field(description="获得物品的章节")


class MemberOf(BaseModel):
    title: StrCoerced = Field(description="角色在该势力中的头衔或等级")


class IsRelatedTo(BaseModel):
    type: StrCoerced = Field(description="关系分类")
    relation: StrCoerced = Field(description="具体关系描述，如'父子'、'盟友'、'敌对'")
    intensity: float = Field(description="情感强度，0到1之间", ge=0, le=1)
    status: StrCoerced = Field(description="关系状态，如'稳定'、'破裂'")
    update_chapter: StrCoerced = Field(description="关系发生变化的章节")


class AffectedBy(BaseModel):
    type: StrCoerced = Field(description="影响的类型，如'约束'、'增强'")
    description: StrCoerced = Field(description="对影响的具体描述")
    chapter: StrCoerced = Field(description="影响发生的章节")


class LocatedAt(BaseModel):
    status: StrCoerced = Field(description="位置状态，如'当前位于'、'曾经位于'")
    chapter: StrCoerced = Field(description="发生位置关系的章节")


class PartOf(BaseModel):
    description: StrCoerced = Field(description="对层级关系的描述，如'内部区域'")


class Character(BaseModel):
    role: OptionalStrCoerced = Field(None, description="角色在故事中的主要职责或身份")
    description: OptionalStrCoerced = Field(None, description="对角色的简短描述")
    status: OptionalStrCoerced = Field(None, description="角色的当前状态")
    level: OptionalStrCoerced = Field(None, description="角色的实力级别或经验等级")
    data_stats: OptionalStrCoerced = Field(None, description="角色的数据状态")


class Event(BaseModel):
    chapter: OptionalStrCoerced = Field(None, description="该事件主要发生的章节")
    status: OptionalStrCoerced = Field(None, description="事件的当前状态")


class Faction(BaseModel):
    type: OptionalStrCoerced = Field(None, description="势力的类型")
    alignment: OptionalStrCoerced = Field(None, description="势力的阵营立场")
    description: OptionalStrCoerced = Field(None, description="对该势力的简短描述")


class Skill(BaseModel):
    type: OptionalStrCoerced = Field(None, description="技能的类别")
    number_counter: OptionalStrCoerced = Field(None, description="技能的数量信息和数量的累加信息")
    description: OptionalStrCoerced = Field(None, description="对技能效果的描述")
    status: OptionalStrCoerced = Field(None, description="技能的当前状态")


class Item(BaseModel):
    type: OptionalStrCoerced = Field(None, description="物品的类别")
    description: OptionalStrCoerced = Field(None, description="对物品的描述")
    number_counter: OptionalStrCoerced = Field(None, description="物品的数量信息和数量的累加信息")
    status: OptionalStrCoerced = Field(None, description="物品的当前状态")


class Location(BaseModel):
    type: OptionalStrCoerced = Field(None, description="地点的类别")
    description: OptionalStrCoerced = Field(None, description="对地点的描述")


class Concept(BaseModel):
    type: OptionalStrCoerced = Field(None, description="概念的类别")
    description: OptionalStrCoerced = Field(None, description="对该抽象概念的详细解释")


class CycleNode(BaseModel):
    cycle_type: OptionalStrCoerced = Field(None, description="循环类型")
    boundary: OptionalStrCoerced = Field(None, description="循环边界，如'起始章节-结束章节'")
    length: Optional[int] = Field(None, description="循环长度")
    rating: Optional[float] = Field(None, description="循环评分")


class DriveNode(BaseModel):
    drive_element: OptionalStrCoerced = Field(None, description="驱动要素名称")
    label: OptionalStrCoerced = Field(None, description="要素标签")
    description: OptionalStrCoerced = Field(None, description="驱动要素详细描述")
    intensity_level: Optional[int] = Field(None, description="强度等级，1-10之间")
    chapter_range: OptionalStrCoerced = Field(None, description="章节范围")
    vector_representation: OptionalStrCoerced = Field(None, description="泛化描述")


class ProcessNode(BaseModel):
    sequence_id: Optional[int] = Field(None, description="序列ID，用于表示事件顺序")
    description: OptionalStrCoerced = Field(None, description="按5W1H结构生成的完整描述（50-80字）")
    chapter_range: OptionalStrCoerced = Field(None, description="事件发生的章节范围")
    importance_weight: Optional[float] = Field(None, description="重要性权重，0-1之间")
    vector_representation: OptionalStrCoerced = Field(None, description="泛化描述")


class ClimaxNode(BaseModel):
    satisfaction_types: Optional[list] = Field(None, description="满足感类型数组")
    value_realization: OptionalStrCoerced = Field(None, description="价值实现方式")
    description: OptionalStrCoerced = Field(None, description="高潮详细描述")
    intensity_level: Optional[int] = Field(None, description="强度等级，1-10之间")
    chapter_range: OptionalStrCoerced = Field(None, description="章节范围")
    vector_representation: OptionalStrCoerced = Field(None, description="泛化描述")


class HarvestNode(BaseModel):
    nidaodi: OptionalStrCoerced = Field(None, description="承启内容")
    description: OptionalStrCoerced = Field(None, description="收获详细描述")
    chapter_range: OptionalStrCoerced = Field(None, description="章节范围")
    vector_representation: OptionalStrCoerced = Field(None, description="泛化描述")


class NEXT(BaseModel):
    from_sequence: Optional[int] = Field(None, description="起始序列ID")
    to_sequence: Optional[int] = Field(None, description="目标序列ID")
    relation_type: Optional[str] = Field(None, description="关系类型，如'时间推进'")


# 通用实体模型映射（7 类通用标签）
ENTITY_MODELS = {
    "Character": Character,
    "Event": Event,
    "Faction": Faction,
    "Skill": Skill,
    "Item": Item,
    "Location": Location,
    "Concept": Concept,
}

# 通用关系类型
EDGE_TYPES: Dict[str, Type[BaseModel]] = {
    "PARTICIPATED_IN": ParticipatedIn,
    "CAUSED": Caused,
    "OWNS": Owns,
    "MEMBER_OF": MemberOf,
    "IS_RELATED_TO": IsRelatedTo,
    "AFFECTED_BY": AffectedBy,
    "LOCATED_AT": LocatedAt,
    "PART_OF": PartOf,
}

# Plot 图实体模型映射（5 类 Plot 标签）
PLOT_ENTITY_MODELS = {
    "Cycle": CycleNode,
    "Drive": DriveNode,
    "Process": ProcessNode,
    "Climax": ClimaxNode,
    "Harvest": HarvestNode,
}

# Plot 图关系类型（NEXT）
PLOT_EDGE_TYPES: Dict[str, Type[BaseModel]] = {
    "NEXT": NEXT,
}
