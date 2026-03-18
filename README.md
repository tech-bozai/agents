# agents

`tech-bozai/agents` 是一个多 agent 仓库，当前内容放在 `skills/` 目录下。

## 目录结构

- `skills/api-doc-drafter`：根据接口描述、示例报文或 OpenAPI/Swagger 片段生成接口文档，可输出 Markdown/PDF。
- `skills/sql-tuning-advisor`：分析 SQL、表结构、执行计划和 ORM 访问模式，定位性能瓶颈并给出索引与改写建议。

## 当前包含的 Agents

### api-doc-drafter

- 生成标准 REST/JSON 接口文档初稿
- 支持 OpenAPI/Swagger 转 Markdown
- 支持 Markdown 渲染为 PDF

### sql-tuning-advisor

- 分析全表扫描、索引缺失、索引失效、子查询低效、深分页等问题
- 支持 PostgreSQL / MySQL / SQLite 差异化建议
- 支持 ORM / N+1 / 批量预加载场景分析

## 使用方式

每个 agent 都是独立 skill 目录，核心文件包括：

- `SKILL.md`
- `agents/openai.yaml`
- `references/`
- `scripts/`（如果该 agent 需要）
