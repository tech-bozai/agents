#!/usr/bin/env python3
"""Convert OpenAPI/Swagger fragments into a Markdown API draft."""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
PREFERRED_REQUEST_MEDIA_TYPES = (
    "application/json",
    "multipart/form-data",
    "application/x-www-form-urlencoded",
)
PREFERRED_RESPONSE_MEDIA_TYPES = ("application/json", "application/problem+json")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="将 OpenAPI/Swagger 文档或片段转换为 Markdown 接口文档草稿。"
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="-",
        help="输入文件路径；不传或传 - 时从标准输入读取。",
    )
    parser.add_argument("--path", help="目标接口路径，例如 /users/{id}")
    parser.add_argument(
        "--method",
        help="目标请求方式，例如 get/post；当输入中只有一个接口时可省略。",
    )
    parser.add_argument("--output", help="输出 Markdown 文件路径；默认写到标准输出。")
    return parser.parse_args()


def read_input(source: str) -> tuple[str, str]:
    if source == "-":
        return sys.stdin.read(), "stdin"
    path = Path(source)
    return path.read_text(encoding="utf-8"), str(path)


def parse_input(text: str, source_name: str) -> dict[str, Any]:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = parse_yaml_with_ruby(text, source_name)

    if not isinstance(parsed, dict):
        raise SystemExit("输入必须是 JSON/YAML 对象，而不是数组或纯文本。")
    return parsed


def parse_yaml_with_ruby(text: str, source_name: str) -> dict[str, Any]:
    ruby_code = """
require "json"
require "yaml"

input = STDIN.read
data = YAML.safe_load(input, permitted_classes: [], aliases: true)
STDOUT.write(JSON.generate(data))
"""
    result = subprocess.run(
        ["ruby", "-e", ruby_code],
        input=text,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.strip() or f"{source_name} 既不是有效 JSON，也不是可解析的 YAML。"
        raise SystemExit(message)
    try:
        parsed = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"YAML 解析结果不是有效 JSON：{exc}") from exc

    if not isinstance(parsed, dict):
        raise SystemExit("YAML 内容必须解析为对象。")
    return parsed


def looks_like_operation(node: Any) -> bool:
    return isinstance(node, dict) and any(
        key in node for key in ("responses", "parameters", "requestBody", "summary", "operationId")
    )


def looks_like_path_item(node: Any) -> bool:
    return isinstance(node, dict) and any(method in node for method in HTTP_METHODS)


def resolve_pointer(root: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        raise ValueError(f"只支持本地引用，当前不支持：{ref}")
    current: Any = root
    for part in ref[2:].split("/"):
        token = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, dict) or token not in current:
            raise ValueError(f"无法解析引用：{ref}")
        current = current[token]
    return current


def materialize(node: Any, root: dict[str, Any], seen: set[str] | None = None) -> Any:
    if seen is None:
        seen = set()

    if isinstance(node, list):
        return [materialize(item, root, seen.copy()) for item in node]

    if not isinstance(node, dict):
        return node

    if "$ref" in node:
        ref = node["$ref"]
        if not isinstance(ref, str):
            return node
        if ref in seen:
            return {
                "type": "object",
                "description": f"循环引用 {ref}（待展开）",
            }
        resolved = materialize(resolve_pointer(root, ref), root, seen | {ref})
        if isinstance(resolved, dict):
            merged = copy.deepcopy(resolved)
            for key, value in node.items():
                if key == "$ref":
                    continue
                merged[key] = materialize(value, root, seen.copy())
            return merged
        return resolved

    return {key: materialize(value, root, seen.copy()) for key, value in node.items()}


def collect_operations(doc: dict[str, Any]) -> list[tuple[str, str, dict[str, Any], dict[str, Any]]]:
    operations: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
    for path, path_item in doc.get("paths", {}).items():
        if not isinstance(path_item, dict):
            continue
        for method in HTTP_METHODS:
            operation = path_item.get(method)
            if isinstance(operation, dict):
                operations.append((path, method, operation, path_item))
    return operations


def select_operation(
    doc: dict[str, Any], path_arg: str | None, method_arg: str | None
) -> tuple[str, str, dict[str, Any], dict[str, Any]]:
    operations = collect_operations(doc)
    if not operations:
        raise SystemExit("未在输入中找到任何 paths/methods。")

    selected = operations
    if path_arg:
        selected = [item for item in selected if item[0] == path_arg]
        if not selected:
            raise SystemExit(f"未找到路径 {path_arg}。")

    if method_arg:
        method = method_arg.lower()
        selected = [item for item in selected if item[1] == method]
        if not selected:
            raise SystemExit(f"未找到方法 {method_arg}。")

    if len(selected) == 1:
        return selected[0]

    if path_arg and not method_arg:
        methods = ", ".join(sorted(item[1].upper() for item in selected))
        raise SystemExit(f"路径 {path_arg} 存在多个方法，请通过 --method 指定：{methods}")

    if not path_arg and not method_arg:
        choices = "\n".join(f"- {method.upper()} {path}" for path, method, _, _ in selected[:20])
        raise SystemExit(f"输入中包含多个接口，请通过 --path/--method 指定：\n{choices}")

    raise SystemExit("无法唯一定位目标接口，请补充 --path/--method。")


def detect_operation(
    doc: dict[str, Any], path_arg: str | None, method_arg: str | None
) -> tuple[dict[str, Any], str, str, dict[str, Any], dict[str, Any]]:
    if "paths" in doc and ("openapi" in doc or "swagger" in doc):
        path, method, operation, path_item = select_operation(doc, path_arg, method_arg)
        return doc, path, method, materialize(path_item, doc), materialize(operation, doc)

    if "paths" in doc:
        path, method, operation, path_item = select_operation(doc, path_arg, method_arg)
        return doc, path, method, materialize(path_item, doc), materialize(operation, doc)

    if "path" in doc and "method" in doc and isinstance(doc.get("operation"), dict):
        path = doc["path"]
        method = str(doc["method"]).lower()
        operation = materialize(doc["operation"], doc)
        path_item = materialize(doc.get("pathItem", {}), doc)
        return doc, path, method, path_item, operation

    if looks_like_path_item(doc):
        if not path_arg:
            raise SystemExit("输入看起来是 path item 片段，请通过 --path 指定接口路径。")
        methods = [method for method in HTTP_METHODS if method in doc]
        if method_arg:
            method = method_arg.lower()
            if method not in doc:
                raise SystemExit(f"path item 中不存在方法 {method_arg}。")
        elif len(methods) == 1:
            method = methods[0]
        else:
            joined = ", ".join(item.upper() for item in methods)
            raise SystemExit(f"path item 中包含多个方法，请通过 --method 指定：{joined}")
        return doc, path_arg, method, materialize(doc, doc), materialize(doc[method], doc)

    if looks_like_operation(doc):
        if not path_arg:
            raise SystemExit("输入看起来是单个 operation 片段，请通过 --path 指定接口路径。")
        method = (method_arg or doc.get("method"))
        if not method:
            raise SystemExit("输入看起来是单个 operation 片段，请通过 --method 指定请求方式。")
        return doc, path_arg, str(method).lower(), {}, materialize(doc, doc)

    raise SystemExit("无法识别输入结构。请提供完整 OpenAPI 文档、path item 或 operation 片段。")


def pick_media_type(content: dict[str, Any] | None, preferred: tuple[str, ...]) -> tuple[str | None, dict[str, Any]]:
    if not isinstance(content, dict) or not content:
        return None, {}
    for media_type in preferred:
        if media_type in content and isinstance(content[media_type], dict):
            return media_type, content[media_type]
    for media_type, media in content.items():
        if isinstance(media, dict):
            return media_type, media
    return None, {}


def merge_all_of(schema: dict[str, Any]) -> dict[str, Any]:
    if "allOf" not in schema or not isinstance(schema["allOf"], list):
        return schema

    merged: dict[str, Any] = {}
    required: list[str] = []
    properties: dict[str, Any] = {}
    for item in schema["allOf"]:
        if not isinstance(item, dict):
            continue
        normalized = merge_all_of(item)
        for key, value in normalized.items():
            if key == "required" and isinstance(value, list):
                required.extend(str(entry) for entry in value)
            elif key == "properties" and isinstance(value, dict):
                properties.update(value)
            elif key not in ("required", "properties"):
                merged[key] = value
    if properties:
        merged["properties"] = properties
    if required:
        merged["required"] = sorted(set(required))
    return merged


def normalize_schema(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {}
    schema = merge_all_of(schema)
    if "$ref" in schema:
        return schema
    return schema


def schema_type(schema: dict[str, Any]) -> str:
    if "oneOf" in schema:
        return "oneOf<" + ",".join(schema_type(normalize_schema(item)) for item in schema["oneOf"]) + ">"
    if "anyOf" in schema:
        return "anyOf<" + ",".join(schema_type(normalize_schema(item)) for item in schema["anyOf"]) + ">"
    if schema.get("type") == "array":
        item_type = schema_type(normalize_schema(schema.get("items", {})))
        return f"array<{item_type}>"
    value_type = schema.get("type")
    if not value_type and "properties" in schema:
        value_type = "object"
    if not value_type:
        value_type = "object"
    fmt = schema.get("format")
    if fmt:
        return f"{value_type}({fmt})"
    return str(value_type)


def collect_constraints(schema: dict[str, Any]) -> str:
    parts: list[str] = []
    if "enum" in schema and isinstance(schema["enum"], list):
        enum_values = ", ".join(json.dumps(item, ensure_ascii=False) for item in schema["enum"])
        parts.append(f"枚举: {enum_values}")
    if "default" in schema:
        parts.append(f"默认值: {json.dumps(schema['default'], ensure_ascii=False)}")
    if "minimum" in schema:
        parts.append(f"最小值: {schema['minimum']}")
    if "maximum" in schema:
        parts.append(f"最大值: {schema['maximum']}")
    if "minLength" in schema:
        parts.append(f"最短长度: {schema['minLength']}")
    if "maxLength" in schema:
        parts.append(f"最长长度: {schema['maxLength']}")
    if "pattern" in schema:
        parts.append(f"格式: {schema['pattern']}")
    if schema.get("nullable") is True:
        parts.append("允许 null")
    return "；".join(parts)


def example_from_schema(schema: dict[str, Any]) -> tuple[Any, bool]:
    if "example" in schema:
        return schema["example"], False
    if "default" in schema:
        return schema["default"], False
    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        return schema["enum"][0], False
    if "oneOf" in schema and isinstance(schema["oneOf"], list) and schema["oneOf"]:
        return example_from_schema(normalize_schema(schema["oneOf"][0]))
    if "anyOf" in schema and isinstance(schema["anyOf"], list) and schema["anyOf"]:
        return example_from_schema(normalize_schema(schema["anyOf"][0]))

    value_type = schema.get("type")
    if not value_type and "properties" in schema:
        value_type = "object"

    if value_type == "object":
        result: dict[str, Any] = {}
        assumed = False
        for key, child in schema.get("properties", {}).items():
            value, child_assumed = example_from_schema(normalize_schema(child))
            result[key] = value
            assumed = assumed or child_assumed
        return result, True or assumed
    if value_type == "array":
        item_value, item_assumed = example_from_schema(normalize_schema(schema.get("items", {})))
        return [item_value], True or item_assumed
    if value_type == "integer":
        return 0, True
    if value_type == "number":
        return 0, True
    if value_type == "boolean":
        return False, True
    return "string", True


def render_cell(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    return text.replace("|", "\\|").replace("\n", "<br>")


def extract_description(node: dict[str, Any]) -> str:
    parts = [str(node.get("summary", "")).strip(), str(node.get("description", "")).strip()]
    parts = [part for part in parts if part]
    if not parts:
        return "待补充"
    return "；".join(dict.fromkeys(parts))


def parameter_example(parameter: dict[str, Any]) -> Any:
    if "example" in parameter:
        return parameter["example"]
    schema = normalize_schema(parameter.get("schema", {}))
    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]
    return ""


def parameter_constraints(parameter: dict[str, Any]) -> str:
    schema = normalize_schema(parameter.get("schema", {}))
    constraints = collect_constraints(schema)
    if parameter.get("required") and parameter.get("in") == "path":
        constraints = "路径参数固定必填" if not constraints else f"路径参数固定必填；{constraints}"
    return constraints


def parameter_type(parameter: dict[str, Any]) -> str:
    schema = normalize_schema(parameter.get("schema", {}))
    if schema:
        return schema_type(schema)
    if "type" in parameter:
        return str(parameter["type"])
    return "string"


def combine_parameters(path_item: dict[str, Any], operation: dict[str, Any], root: dict[str, Any]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for source in (path_item.get("parameters", []), operation.get("parameters", [])):
        if not isinstance(source, list):
            continue
        for parameter in source:
            resolved = materialize(parameter, root)
            if not isinstance(resolved, dict):
                continue
            key = (str(resolved.get("name", "")), str(resolved.get("in", "")))
            if all(key):
                merged[key] = resolved
    return list(merged.values())


def flatten_schema_rows(
    schema: dict[str, Any],
    root: dict[str, Any],
    *,
    field_name: str,
    required: bool | str,
    rows: list[dict[str, str]],
    location: str,
    add_container_row: bool = True,
) -> None:
    resolved = normalize_schema(materialize(schema, root))

    if "oneOf" in resolved or "anyOf" in resolved:
        rows.append(
            {
                "name": field_name or "body",
                "location": location,
                "type": schema_type(resolved),
                "required": required_to_text(required),
                "description": extract_description(resolved),
                "example": render_cell(example_from_schema(resolved)[0]),
                "constraints": collect_constraints(resolved),
            }
        )
        return

    node_type = resolved.get("type")
    if not node_type and "properties" in resolved:
        node_type = "object"

    if node_type == "object":
        properties = resolved.get("properties", {})
        required_names = set(str(item) for item in resolved.get("required", []))
        if field_name and add_container_row:
            rows.append(
                {
                    "name": field_name,
                    "location": location,
                    "type": schema_type(resolved),
                    "required": required_to_text(required),
                    "description": resolved.get("description", ""),
                    "example": render_cell(example_from_schema(resolved)[0]),
                    "constraints": collect_constraints(resolved),
                }
            )
        if isinstance(properties, dict):
            for child_name, child_schema in properties.items():
                child_field = f"{field_name}.{child_name}" if field_name else str(child_name)
                flatten_schema_rows(
                    normalize_schema(child_schema),
                    root,
                    field_name=child_field,
                    required=str(child_name) in required_names,
                    rows=rows,
                    location=location,
                    add_container_row=True,
                )
        return

    if node_type == "array":
        item_schema = normalize_schema(resolved.get("items", {}))
        array_name = field_name or "[]"
        rows.append(
            {
                "name": array_name,
                "location": location,
                "type": schema_type(resolved),
                "required": required_to_text(required),
                "description": resolved.get("description", ""),
                "example": render_cell(example_from_schema(resolved)[0]),
                "constraints": collect_constraints(resolved),
            }
        )
        item_type = item_schema.get("type")
        if not item_type and "properties" in item_schema:
            item_type = "object"
        if item_type in ("object", "array") or "oneOf" in item_schema or "anyOf" in item_schema:
            flatten_schema_rows(
                item_schema,
                root,
                field_name=f"{array_name}[]",
                required="待确认",
                rows=rows,
                location=location,
                add_container_row=item_type == "array" or "oneOf" in item_schema or "anyOf" in item_schema,
            )
        return

    rows.append(
        {
            "name": field_name or "body",
            "location": location,
            "type": schema_type(resolved),
            "required": required_to_text(required),
            "description": resolved.get("description", ""),
            "example": render_cell(example_from_schema(resolved)[0]),
            "constraints": collect_constraints(resolved),
        }
    )


def required_to_text(required: bool | str) -> str:
    if required == "待确认":
        return "待确认"
    return "是" if bool(required) else "否"


def build_request_sections(
    operation: dict[str, Any], path_item: dict[str, Any], root: dict[str, Any]
) -> tuple[dict[str, list[dict[str, str]]], str, str | None, list[str], list[str]]:
    assumptions: list[str] = []
    pending: list[str] = []
    sections: dict[str, list[dict[str, str]]] = {
        "path": [],
        "query": [],
        "body": [],
        "header": [],
    }

    parameters = combine_parameters(path_item, operation, root)
    for parameter in parameters:
        location = parameter.get("in")
        if location not in sections:
            if location == "cookie":
                location = "header"
            else:
                continue
        if location == "body":
            schema = normalize_schema(parameter.get("schema", {}))
            flatten_schema_rows(
                schema,
                root,
                field_name="",
                required=parameter.get("required", False),
                rows=sections["body"],
                location="body",
                add_container_row=False,
            )
            continue

        row = {
            "name": str(parameter.get("name", "待补充")),
            "location": "body" if location == "formData" else str(location),
            "type": parameter_type(parameter),
            "required": "是" if parameter.get("required") else "否",
            "description": str(parameter.get("description", "")),
            "example": render_cell(parameter_example(parameter)),
            "constraints": parameter_constraints(parameter),
        }
        bucket = "body" if location == "formData" else str(location)
        sections[bucket].append(row)

    request_body = operation.get("requestBody")
    content_type = None
    request_example = ""
    if isinstance(request_body, dict):
        request_body = materialize(request_body, root)
        content_type, media = pick_media_type(request_body.get("content"), PREFERRED_REQUEST_MEDIA_TYPES)
        if content_type:
            all_media_types = list(request_body.get("content", {}).keys())
            if all_media_types and content_type != all_media_types[0]:
                assumptions.append(f"请求体优先使用 {content_type} 作为文档展示媒体类型。")
        else:
            pending.append("请求体存在，但未声明 content 类型。")
            media = {}
        schema = normalize_schema(media.get("schema", {}))
        if schema:
            flatten_schema_rows(
                schema,
                root,
                field_name="",
                required=request_body.get("required", False),
                rows=sections["body"],
                location="body",
                add_container_row=False,
            )
        request_example, request_assumed = extract_media_example(media, schema)
        if request_assumed:
            assumptions.append("请求示例由 schema 自动推断生成。")

    if not content_type and sections["body"]:
        content_type = "application/json（推断）"
        assumptions.append("请求体存在但未声明 Content-Type，按 application/json 处理。")
    if not content_type and not sections["body"]:
        content_type = None

    return sections, request_example, content_type, pending, assumptions


def extract_media_example(media: dict[str, Any], schema: dict[str, Any]) -> tuple[str, bool]:
    if not media and not schema:
        return "", False
    if "example" in media:
        return json.dumps(media["example"], ensure_ascii=False, indent=2), False
    examples = media.get("examples")
    if isinstance(examples, dict):
        for value in examples.values():
            if isinstance(value, dict) and "value" in value:
                return json.dumps(value["value"], ensure_ascii=False, indent=2), False
    if schema:
        example, assumed = example_from_schema(schema)
        return json.dumps(example, ensure_ascii=False, indent=2), assumed
    return "", False


def pick_success_response(responses: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    if not isinstance(responses, dict):
        return None, {}
    preferred_order = ["200", "201", "202", "203", "204", "2XX", "default"]
    for code in preferred_order:
        if code in responses and isinstance(responses[code], dict):
            return code, responses[code]
    two_xx = [
        (code, response)
        for code, response in responses.items()
        if isinstance(code, str) and code.startswith("2") and isinstance(response, dict)
    ]
    if two_xx:
        return sorted(two_xx, key=lambda item: item[0])[0]
    for code, response in responses.items():
        if isinstance(response, dict):
            return str(code), response
    return None, {}


def build_response_section(
    operation: dict[str, Any], root: dict[str, Any]
) -> tuple[list[dict[str, str]], str, list[dict[str, str]], list[str], list[str], str]:
    assumptions: list[str] = []
    pending: list[str] = []
    responses = materialize(operation.get("responses", {}), root)

    success_code, success_response = pick_success_response(responses)
    response_rows: list[dict[str, str]] = []
    response_example = ""
    response_summary = "待补充"
    if success_code and success_response:
        response_summary = success_response.get("description") or f"HTTP {success_code}"
        media_type, media = pick_media_type(success_response.get("content"), PREFERRED_RESPONSE_MEDIA_TYPES)
        if media_type:
            declared_types = list(success_response.get("content", {}).keys())
            if declared_types and media_type != declared_types[0]:
                assumptions.append(f"成功响应优先使用 {media_type} 作为示例媒体类型。")
        else:
            media = {}
        schema = normalize_schema(media.get("schema", {}))
        if schema:
            flatten_schema_rows(
                schema,
                root,
                field_name="",
                required="待确认",
                rows=response_rows,
                location="body",
                add_container_row=False,
            )
        response_example, response_assumed = extract_media_example(media, schema)
        if response_assumed:
            assumptions.append("响应示例由 schema 自动推断生成。")
        if not media and not schema and success_code != "204":
            pending.append(f"成功响应 {success_code} 未提供结构定义。")
    else:
        pending.append("未声明成功响应。")

    error_rows: list[dict[str, str]] = []
    for code, response in responses.items():
        if success_code and str(code) == str(success_code):
            continue
        if not isinstance(response, dict):
            continue
        label = str(code)
        trigger = response.get("description") or "待补充"
        error_rows.append(
            {
                "code": label,
                "meaning": response.get("description") or "待补充",
                "trigger": trigger,
                "advice": "按接口约定处理并记录失败原因",
            }
        )

    return response_rows, response_example, error_rows, pending, assumptions, response_summary


def guess_auth(operation: dict[str, Any], root: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    assumptions: list[str] = []
    pending: list[str] = []
    security = operation.get("security", None)
    if security == []:
        return "无需鉴权", pending, assumptions

    if security is None and isinstance(root.get("security"), list):
        security = root["security"]
    if security == []:
        return "无需鉴权", pending, assumptions

    if security is None:
        pending.append("未声明鉴权方式，需确认是否开放访问。")
        return "待确认", pending, assumptions

    schemes: list[str] = []
    scheme_defs = {}
    if isinstance(root.get("components"), dict):
        scheme_defs = root["components"].get("securitySchemes", {}) or {}
    if not scheme_defs and isinstance(root.get("securityDefinitions"), dict):
        scheme_defs = root.get("securityDefinitions", {})

    if isinstance(security, list):
        for entry in security:
            if not isinstance(entry, dict):
                continue
            for name in entry.keys():
                scheme = scheme_defs.get(name, {})
                scheme_type = scheme.get("type")
                if scheme_type == "http" and scheme.get("scheme") == "bearer":
                    schemes.append("Bearer Token")
                elif scheme_type == "apiKey":
                    location = scheme.get("in", "header")
                    param_name = scheme.get("name", name)
                    schemes.append(f"API Key（{location}: {param_name}）")
                elif scheme_type == "oauth2":
                    schemes.append("OAuth2")
                elif scheme_type:
                    schemes.append(f"{scheme_type}（{name}）")
                else:
                    schemes.append(str(name))

    if not schemes:
        assumptions.append("接口声明了 security，但无法还原具体鉴权细节。")
        return "需鉴权（细节待确认）", pending, assumptions

    return " / ".join(dict.fromkeys(schemes)), pending, assumptions


def title_from_operation(path: str, method: str, operation: dict[str, Any]) -> str:
    return (
        str(operation.get("summary") or "").strip()
        or str(operation.get("operationId") or "").strip()
        or f"{method.upper()} {path}"
    )


def render_table(headers: list[str], rows: list[list[str]]) -> str:
    header_line = "| " + " | ".join(headers) + " |"
    split_line = "| " + " | ".join("---" for _ in headers) + " |"
    if not rows:
        return "\n".join([header_line, split_line, "| " + " | ".join("无" if idx == 0 else "-" for idx in range(len(headers))) + " |"])
    body = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([header_line, split_line] + body)


def render_param_rows(rows: list[dict[str, str]]) -> str:
    return render_table(
        ["参数名", "位置", "类型", "必填", "说明", "示例", "约束"],
        [
            [
                render_cell(row["name"]),
                render_cell(row["location"]),
                render_cell(row["type"]),
                render_cell(row["required"]),
                render_cell(row["description"]),
                render_cell(row["example"]),
                render_cell(row["constraints"]),
            ]
            for row in rows
        ],
    )


def render_response_rows(rows: list[dict[str, str]]) -> str:
    return render_table(
        ["字段名", "类型", "必返", "说明", "示例", "备注"],
        [
            [
                render_cell(row["name"]),
                render_cell(row["type"]),
                render_cell(row["required"]),
                render_cell(row["description"]),
                render_cell(row["example"]),
                render_cell(row["constraints"]),
            ]
            for row in rows
        ],
    )


def render_error_rows(rows: list[dict[str, str]]) -> str:
    return render_table(
        ["错误码/状态码", "含义", "触发条件", "处理建议"],
        [
            [
                render_cell(row["code"]),
                render_cell(row["meaning"]),
                render_cell(row["trigger"]),
                render_cell(row["advice"]),
            ]
            for row in rows
        ],
    )


def strip_blank_lines(text: str) -> str:
    lines = text.splitlines()
    compact: list[str] = []
    previous_blank = False
    for line in lines:
        blank = line.strip() == ""
        if blank and previous_blank:
            continue
        compact.append(line.rstrip())
        previous_blank = blank
    return "\n".join(compact).strip() + "\n"


def build_markdown(
    *,
    root: dict[str, Any],
    path: str,
    method: str,
    path_item: dict[str, Any],
    operation: dict[str, Any],
) -> str:
    request_sections, request_example, content_type, request_pending, request_assumptions = build_request_sections(
        operation, path_item, root
    )
    response_rows, response_example, error_rows, response_pending, response_assumptions, response_summary = (
        build_response_section(operation, root)
    )
    auth_text, auth_pending, auth_assumptions = guess_auth(operation, root)

    pending = request_pending + response_pending + auth_pending
    assumptions = request_assumptions + response_assumptions + auth_assumptions

    if not request_example and request_sections["body"]:
        request_example = "{}"
        pending.append("请求体已解析出字段，但没有明确示例。")
    if not response_example and response_rows:
        response_example = "{}"
        pending.append("成功响应已解析出字段，但没有明确示例。")
    if not error_rows:
        error_rows = [
            {
                "code": "待补充",
                "meaning": "待补充",
                "trigger": "未提供错误响应定义",
                "advice": "与后端确认错误码和处理方式",
            }
        ]

    description = extract_description(operation)
    input_sources = "OpenAPI/Swagger 文档或片段"
    request_note = str(operation.get("description", "")).strip() or "待补充"
    request_info_rows = [
        ["请求方式", method.upper()],
        ["请求路径", f"`{path}`"],
        ["Content-Type", content_type or "无请求体或待确认"],
        ["鉴权方式", auth_text],
        ["调用说明", request_note],
    ]

    parts = [
        f"# {title_from_operation(path, method, operation)}",
        "",
        "## 接口说明",
        f"- 用途：{description}",
        f"- 输入来源：{input_sources}",
        "",
        "## 请求信息",
        render_table(["字段", "说明"], request_info_rows),
        "",
        "## 请求参数",
        "",
        "### Path 参数",
        render_param_rows(request_sections["path"]),
        "",
        "### Query 参数",
        render_param_rows(request_sections["query"]),
        "",
        "### Header 参数" if request_sections["header"] else "### Header 参数（如有）",
        render_param_rows(request_sections["header"]),
        "",
        "### Body 参数",
        render_param_rows(request_sections["body"]),
        "",
        "## 请求示例",
        "```json",
        request_example or "{}",
        "```",
        "",
        "## 响应说明",
        f"- 成功条件：{response_summary}",
        "- 失败条件：见错误码及失败响应定义",
        "",
        "## 响应字段",
        render_response_rows(response_rows),
        "",
        "## 响应示例",
        "```json",
        response_example or "{}",
        "```",
        "",
        "## 错误码",
        render_error_rows(error_rows),
        "",
        "## 待确认项",
    ]

    if pending:
        parts.extend(f"- {item}" for item in dict.fromkeys(pending))
    else:
        parts.append("- 无")

    parts.extend(["", "## 假设说明"])
    if assumptions:
        parts.extend(f"- {item}" for item in dict.fromkeys(assumptions))
    else:
        parts.append("- 无")

    return strip_blank_lines("\n".join(parts))


def main() -> None:
    args = parse_args()
    text, source_name = read_input(args.input)
    doc = parse_input(text, source_name)
    root, path, method, path_item, operation = detect_operation(doc, args.path, args.method)
    markdown = build_markdown(
        root=root,
        path=path,
        method=method,
        path_item=path_item,
        operation=operation,
    )

    if args.output:
        Path(args.output).write_text(markdown, encoding="utf-8")
    else:
        sys.stdout.write(markdown)


if __name__ == "__main__":
    main()
