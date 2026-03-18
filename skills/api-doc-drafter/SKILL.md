---
name: api-doc-drafter
description: 根据接口功能描述、请求路径、请求方式、字段定义、示例报文、代码片段、Swagger/OpenAPI 文档或零散需求说明生成标准 REST/JSON 接口文档初稿，并按用户要求输出 Markdown、PDF 或两者。用于快速起草单接口文档、把聊天记录或需求整理成接口说明、将 OpenAPI/Swagger 片段转成可读文档、补全缺失骨架、将 Markdown 接口文档渲染成 PDF、或在信息不完整时输出带假设与待确认项的接口文档。
---

# Api Doc Drafter

## 核心目标

把零散接口信息整理成可评审、可继续编辑的接口文档初稿。
默认面向 HTTP REST + JSON 场景；如果用户明确指定 RPC、GraphQL、表单提交或文件上传，再按指定协议调整结构。

生成文档时优先输出结构完整、标注清楚的草稿，而不是追求“假装完全正确”。
遇到缺失信息时，保留字段名与上下文，显式标记推断、待确认项和未提供内容。

## 执行流程

### 1. 归拢输入

接受以下任一输入形式：

- 自然语言接口描述
- 字段表或数据字典
- 示例请求/响应 JSON
- 路径、请求方式、鉴权方式、错误码等零散信息
- 代码片段、Swagger/OpenAPI 片段、数据库字段映射

优先抽取以下最小信息集：

- 接口目的
- 请求方式与路径
- 鉴权或调用前置条件
- 路径参数、查询参数、请求体字段
- 响应字段与成功/失败示例
- 错误码或错误场景

### 2. 控制追问

如果关键信息可以从上下文可靠推断，直接继续，并在文档中标记 `推断`。
只有在以下情况才追问，而且一次只问最关键的问题：

- 用户要交付文档，但没有说明要 `md`、`pdf` 还是 `md+pdf`
- 无法判断请求方式或路径
- 无法区分参数位置（path/query/body）
- 返回结构存在多种合理解释且会显著影响文档
- 用户明确要求“不要假设”

如果用户没有补充，仍然输出完整草稿，并把未确认内容写进“待确认项”。

### 3. 生成文档

生成时遵守以下规则：

- 使用中文输出，保留接口路径、字段名、枚举值等原始标识
- 先判断用户需要的输出格式：`md`、`pdf`、`md+pdf`
- 如果用户没有明确指定格式，先追问一次要 `md`、`pdf` 还是 `md+pdf`
- 如果当前场景不适合等待回复，默认输出 Markdown
- 按参数位置拆分表格：`Path 参数`、`Query 参数`、`Body 参数`
- 明确标记 `必填/可选`、类型、说明、示例值、约束
- 响应结构同时提供“字段表”和“JSON 示例”
- 对推断内容加上 `推断` 标记，不把推断伪装成事实
- 对冲突信息单独列出，不私自选边
- 对缺失错误码时，只能写通用占位说明或明显成立的 HTTP 状态；不要编造业务码

### 4. PDF 输出走二段式流程

如果用户要求 PDF，先完成 Markdown 初稿，再运行 `{baseDir}/scripts/markdown_to_pdf.py`。
不要直接跳过 Markdown 阶段；Markdown 是内容校对和 diff 的基线。

常用命令：

```bash
python3 {baseDir}/scripts/markdown_to_pdf.py draft.md --output output/pdf/api-doc.pdf
```

执行 PDF 输出时遵守以下规则：

- 优先让 Markdown 内容正确，再关注 PDF 样式
- PDF 必须保留章节层级、表格、代码块和页码
- 如果缺少 `reportlab`，先安装：`python3 -m pip install reportlab`，或使用 `uv pip install reportlab`
- 如果因为缺少 `reportlab` 无法生成 PDF，明确返回三项：`Markdown 已生成路径`、`安装命令`、`重试命令`
- 如果环境里有 `pdftoppm`，生成后渲染成 PNG 做视觉检查
- 如果环境里没有 `pdftoppm`，至少做 PDF 文件存在性和文本可读性抽检，并明确告知用户未做视觉验收

如果输入是 OpenAPI/Swagger，优先用统一入口按所需格式输出：

```bash
python3 {baseDir}/scripts/openapi_to_artifacts.py openapi.yaml --path /users/{id} --method get --output-prefix output/api-doc --formats md
python3 {baseDir}/scripts/openapi_to_artifacts.py openapi.yaml --path /users/{id} --method get --output-prefix output/api-doc --formats pdf
python3 {baseDir}/scripts/openapi_to_artifacts.py openapi.yaml --path /users/{id} --method get --output-prefix output/api-doc --formats both
```

### 5. OpenAPI/Swagger 优先走脚本

如果用户提供的是 OpenAPI/Swagger 文件或片段，优先运行 `{baseDir}/scripts/openapi_to_markdown.py` 生成首版，再人工检查以下内容：

- 接口名称是否符合中文文档习惯
- 鉴权方式是否需要补充成公司约定表述
- 自动推断的请求/响应示例是否需要替换成真实示例
- 错误码表是否还需补业务码说明

常用命令：

```bash
python3 {baseDir}/scripts/openapi_to_markdown.py openapi.yaml --path /users/{id} --method get
python3 {baseDir}/scripts/openapi_to_markdown.py operation.json --path /orders --method post --output draft.md
python3 {baseDir}/scripts/openapi_to_artifacts.py openapi.yaml --path /users/{id} --method get --output-prefix output/api-doc --formats md
python3 {baseDir}/scripts/openapi_to_artifacts.py openapi.yaml --path /users/{id} --method get --output-prefix output/api-doc --formats pdf
python3 {baseDir}/scripts/openapi_to_artifacts.py openapi.yaml --path /users/{id} --method get --output-prefix output/api-doc --formats both
```

脚本支持：

- 完整 OpenAPI 文档
- 单个 `path item` 片段
- 单个 `operation` 片段
- JSON 输入；YAML 输入通过系统 Ruby 解析，不依赖 `PyYAML`

如果最终交付格式明确，优先运行 `{baseDir}/scripts/openapi_to_artifacts.py --formats ...`。
如果只需要对现有 Markdown 做 PDF 渲染，则运行 `{baseDir}/scripts/markdown_to_pdf.py`。

### 6. 使用标准结构

每次起草时都参考 `{baseDir}/references/template.md` 的章节顺序和表格列定义。
如果用户给了企业模板，优先贴合企业模板；否则保持该参考模板的通用结构。

### 7. 处理常见场景

对常见接口类型使用以下默认策略：

- 查询列表接口：补充分页参数、筛选参数、排序参数的占位项
- 详情接口：突出路径参数、返回对象结构
- 新增/修改接口：重点展开请求体字段约束和校验规则
- 删除接口：重点写明路径参数、幂等性说明和返回状态
- 上传接口：明确 `Content-Type`、文件字段、大小/格式限制
- 回调接口：补充调用来源、验签方式、重试规则占位项

### 8. 输出收尾

在文档末尾附加：

- `待确认项`：列出需要产品、后端或调用方确认的内容
- `假设说明`：列出为了成稿所做的合理推断
- `输入来源`：简述依据了哪些材料，例如“用户描述”“示例 JSON”“代码片段”
- 如果用户选择 `md+pdf`，同时保留两份文件
- 如果用户只选 `pdf`，成功后不强制保留 Markdown 中间文件

## 质量要求

- 优先可编辑性，不优先辞藻
- 优先结构完整，不优先绝对齐全
- 优先保持原始命名，不擅自重命名字段
- 优先暴露不确定性，不掩盖信息缺口
- PDF 交付时优先保证可读性，不追求花哨排版

## 参考资源

需要输出接口文档时，读取 `{baseDir}/references/template.md`。
如果输入是 OpenAPI/Swagger，优先运行 `{baseDir}/scripts/openapi_to_markdown.py`。
如果需要按指定格式产出文档，运行 `{baseDir}/scripts/openapi_to_artifacts.py --formats md|pdf|both`。
如果用户要求 PDF，运行 `{baseDir}/scripts/markdown_to_pdf.py`。
如果用户输入中包含企业内部字段规范或错误码规范，再按用户材料覆盖该参考模板。
