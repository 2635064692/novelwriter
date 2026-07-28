# Plan Check Results

## Codex reviewer
| severity | item | fix applied |
|---|---|---|
| HIGH | 附录 remove_exist_episode 冲突 | 是 |
| HIGH | MENTIONS 预检索 UUID | 是 |
| MEDIUM | 章节编号乱序 | 是 |
| LOW | tasks §10 引用 | 是 |

## Gemini reviewer
| severity | item | fix applied |
|---|---|---|
| CRITICAL | 幽灵边 | 主计划 safe delete 已覆盖 + 附录对齐 |
| HIGH | MENTIONS UUID | 是 |
| MEDIUM | valid_at | 主计划已要求同一 reference_time |
| MEDIUM | 属性回滚 | 接受全局最新属性语义（非目标） |
| LOW | shell 失败校验 | 主计划 attach 失败计入聚合错误 |

## Local gates
PASS: §1/2/3/4/6/7/8 present; 6.A+6.B; tasks plan: refs resolve.
