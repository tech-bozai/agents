# SQL 优化输入模板

把下面模板里的内容补充后发给 Agent。信息不全也可以提交，但至少建议提供 `待优化 SQL`、`表结构`、`已有索引`。

~~~~markdown
请帮我分析下面 SQL 的性能问题，并给出优化建议。

## 数据库信息
- 数据库类型/版本：
- 场景：OLTP / 报表 / 定时任务 / 其他

## 业务目标
- 这条 SQL 是做什么的：
- 当前现象：慢查询 / CPU 高 / IO 高 / 超时 / 锁等待 / 其他
- 期望目标：例如从 3s 降到 300ms 以内

## 待优化 SQL
~~~sql
-- 在这里粘贴 SQL
~~~

## 表结构
~~~sql
-- 在这里粘贴 SHOW CREATE TABLE、DDL 或字段说明
~~~

## 已有索引
~~~sql
-- 在这里粘贴索引定义，或直接写“仅主键”“未知”
~~~

## 执行计划（可选但强烈建议）
~~~text
-- 在这里粘贴 EXPLAIN / EXPLAIN ANALYZE 结果
~~~

## 应用侧访问模式（可选）
- 是否由 ORM 生成：
- 是否在循环里重复执行相似 SQL：
- 是否是列表页/详情页/批处理任务：
- 是否怀疑存在 N+1 查询：

## 数据量与分布（可选）
- 主表行数：
- 关联表行数：
- 过滤条件的选择性：
- 是否按时间持续增长：

## 约束条件（可选）
- 是否允许新增索引：
- 是否允许改写 SQL：
- 是否允许增加中间表/缓存/预聚合：
- 是否必须完全保持原语义：
~~~~

## 执行计划补充建议

- PostgreSQL：优先提供 `EXPLAIN (ANALYZE, BUFFERS)` 输出，便于判断读放大和缓存命中
- MySQL：优先提供 `EXPLAIN ANALYZE` 或 `EXPLAIN FORMAT=JSON` 输出

## 最小输入示例

~~~~markdown
请帮我分析下面 SQL 的性能问题，并给出优化建议。

## 数据库信息
- 数据库类型/版本：MySQL 8.0
- 场景：OLTP

## 待优化 SQL
~~~sql
SELECT id, user_id, created_at
FROM orders
WHERE user_id = 12345
  AND status = 1
  AND created_at >= '2026-03-01'
ORDER BY created_at DESC, id DESC
LIMIT 100 OFFSET 20000;
~~~

## 表结构
~~~sql
CREATE TABLE orders (
  id BIGINT PRIMARY KEY,
  user_id BIGINT NOT NULL,
  status TINYINT NOT NULL,
  created_at DATETIME NOT NULL,
  amount DECIMAL(10,2) NOT NULL,
  KEY idx_user_id (user_id),
  KEY idx_created_at (created_at)
);
~~~

## 已有索引
~~~sql
PRIMARY KEY (id)
KEY idx_user_id (user_id)
KEY idx_created_at (created_at)
~~~

## 应用侧访问模式（可选）
- 是否由 ORM 生成：否
- 是否在循环里重复执行相似 SQL：否
- 是否是列表页/详情页/批处理任务：列表页
- 是否怀疑存在 N+1 查询：否
~~~~
