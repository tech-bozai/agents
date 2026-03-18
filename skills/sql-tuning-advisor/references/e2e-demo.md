# SQL 优化 Agent 端到端演示

下面是一份更贴近真实业务的 PostgreSQL + ORM 场景示例。
文档分为两部分：

- 模拟用户输入
- 按当前 `sql-tuning-advisor` 规则生成的完整输出

## 模拟用户输入

~~~~markdown
请帮我分析下面 SQL 和 ORM 访问模式的性能问题，并给出优化建议。

## 数据库信息
- 数据库类型/版本：PostgreSQL 15
- 场景：SaaS 管理后台列表页

## 业务目标
- 这组查询用于后台“店铺列表”接口
- 当前现象：接口 p95 接近 2.8s，峰值时数据库 CPU 飙高
- 期望目标：接口 p95 降到 250ms 以内

## 应用侧访问模式
- ORM：Prisma
- 是否在循环里重复执行相似 SQL：是
- 是否是列表页/详情页/批处理任务：列表页
- 是否怀疑存在 N+1 查询：是

应用代码大致如下：

~~~ts
const shops = await prisma.shop.findMany({
  where: { tenantId, deletedAt: null },
  orderBy: [{ updatedAt: 'desc' }, { id: 'desc' }],
  skip: 4000,
  take: 20,
  select: { id: true, name: true, ownerId: true, updatedAt: true }
});

for (const shop of shops) {
  shop.owner = await prisma.user.findUnique({
    where: { id: shop.ownerId },
    select: { id: true, email: true, displayName: true }
  });

  shop.paidOrderCount = await prisma.order.count({
    where: {
      shopId: shop.id,
      status: 'PAID',
      createdAt: { gte: startAt }
    }
  });
}
~~~

## 待优化 SQL
主查询：

~~~sql
SELECT id, name, owner_id, updated_at
FROM shop
WHERE tenant_id = $1
  AND deleted_at IS NULL
ORDER BY updated_at DESC, id DESC
LIMIT 20 OFFSET 4000;
~~~

循环中的 owner 查询：

~~~sql
SELECT id, email, display_name
FROM "user"
WHERE id = $1;
~~~

循环中的订单计数查询：

~~~sql
SELECT count(*)
FROM "order"
WHERE shop_id = $1
  AND status = 'PAID'
  AND created_at >= $2;
~~~

## 表结构
~~~sql
CREATE TABLE shop (
  id BIGSERIAL PRIMARY KEY,
  tenant_id BIGINT NOT NULL,
  owner_id BIGINT NOT NULL,
  name TEXT NOT NULL,
  deleted_at TIMESTAMPTZ NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE "user" (
  id BIGSERIAL PRIMARY KEY,
  email TEXT NOT NULL,
  display_name TEXT NOT NULL
);

CREATE TABLE "order" (
  id BIGSERIAL PRIMARY KEY,
  shop_id BIGINT NOT NULL REFERENCES shop(id),
  status TEXT NOT NULL,
  amount NUMERIC(12, 2) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
~~~

## 已有索引
~~~sql
shop:
  PRIMARY KEY (id)
  INDEX idx_shop_tenant_id (tenant_id)
  INDEX idx_shop_owner_id (owner_id)

user:
  PRIMARY KEY (id)

order:
  PRIMARY KEY (id)
  INDEX idx_order_shop_id (shop_id)
  INDEX idx_order_created_at (created_at)
~~~

## 执行计划
主查询 `EXPLAIN (ANALYZE, BUFFERS)`：

~~~text
Limit  (actual time=1482.431..1482.447 rows=20 loops=1)
  Buffers: shared hit=6200 read=340
  ->  Sort  (actual time=1481.902..1482.221 rows=4020 loops=1)
        Sort Key: updated_at DESC, id DESC
        Sort Method: top-N heapsort  Memory: 780kB
        Buffers: shared hit=6200 read=340
        ->  Bitmap Heap Scan on shop  (actual time=18.227..1437.664 rows=41896 loops=1)
              Recheck Cond: (tenant_id = 42)
              Filter: (deleted_at IS NULL)
              Rows Removed by Filter: 9130
              Heap Blocks: exact=6021
              Buffers: shared hit=6192 read=340
              ->  Bitmap Index Scan on idx_shop_tenant_id  (actual time=11.054..11.055 rows=51026 loops=1)
                    Index Cond: (tenant_id = 42)
                    Buffers: shared hit=171
~~~

订单计数查询 `EXPLAIN (ANALYZE, BUFFERS)`：

~~~text
Aggregate  (actual time=32.105..32.106 rows=1 loops=20)
  Buffers: shared hit=14560 read=210
  ->  Bitmap Heap Scan on "order"  (actual time=4.521..31.287 rows=1268 loops=20)
        Recheck Cond: (shop_id = $1)
        Filter: ((status = 'PAID'::text) AND (created_at >= $2))
        Rows Removed by Filter: 4812
        Heap Blocks: exact=13240
        Buffers: shared hit=14560 read=210
        ->  Bitmap Index Scan on idx_order_shop_id  (actual time=1.117..1.117 rows=6080 loops=20)
              Index Cond: (shop_id = $1)
              Buffers: shared hit=1320
~~~

## 数据量与分布
- shop：约 320 万行
- order：约 1.8 亿行
- 单租户 shop 大约 5 万行
- paid 订单约占 35%
- 数据按时间持续增长

## 约束条件
- 允许新增索引：是
- 允许改写 SQL：是
- 允许调整 ORM 写法：是
- 是否必须完全保持原语义：是
~~~~

## 按当前 Agent 规则生成的完整输出

### 1. 诊断结论

高置信结论有 3 个：

- 这是典型的 ORM N+1 问题。一次列表请求至少会触发 `1 + 20 + 20 = 41` 条 SQL，数据库压力不是来自单条查询，而是来自“分页主查询 + 循环查询 owner + 循环查询订单计数”的组合。
- 店铺主查询缺少能同时支撑 `tenant_id` 过滤、`deleted_at IS NULL` 条件和 `updated_at DESC, id DESC` 排序的索引，因此执行计划出现了 `Bitmap Heap Scan + Sort`，并且读取了大量 heap blocks。
- 订单计数查询虽然命中了 `idx_order_shop_id`，但仍需在堆表中过滤 `status='PAID'` 和 `created_at >= $2`，再加上 `loops=20`，整体读放大明显。

中低置信补充：

- 如果后台页面允许连续翻页而不要求“直接跳到第 201 页”，那么当前 `OFFSET 4000` 可以改成基于游标的翻页，收益通常会比较明显。

### 2. 瓶颈明细

问题：店铺主查询排序未被索引支撑。  
证据：执行计划中出现 `Sort Key: updated_at DESC, id DESC`，且主路径是 `Bitmap Heap Scan on shop` 后再 `Sort`。  
影响：数据库需要先取出大量候选行，再做排序和截断，响应时间被拉高。

问题：`tenant_id` 过滤后仍需额外过滤软删除状态。  
证据：`Rows Removed by Filter: 9130`，说明 `idx_shop_tenant_id` 只能解决租户过滤，不能直接筛掉 `deleted_at IS NULL` 之外的数据。  
影响：读取了更多 heap blocks，增加 CPU 和 I/O。

问题：深分页。  
证据：主查询使用 `LIMIT 20 OFFSET 4000`。  
影响：即使只返回 20 行，数据库仍要处理前 4020 行的有序结果，页码越深越慢。

问题：订单计数查询是高频重复子查询。  
证据：`Aggregate ... loops=20`，并且每次都走 `Bitmap Heap Scan on "order"`。  
影响：单次计数 32ms 看似不算极慢，但 20 次叠加后已成为列表接口的主要耗时来源。

问题：订单计数索引过滤不完整。  
证据：`Rows Removed by Filter: 4812`，说明通过 `shop_id` 命中后，大量记录还要再按 `status` 和时间范围过滤。  
影响：堆表读取量大，`Buffers: shared hit=14560 read=210`，缓存与磁盘压力都偏高。

### 3. 优化方案

#### 索引建议

建议 1：为店铺列表主查询建立部分复合索引。

```sql
CREATE INDEX CONCURRENTLY idx_shop_tenant_active_updated_id
ON shop (tenant_id, updated_at DESC, id DESC)
WHERE deleted_at IS NULL;
```

原因：

- 这是 PostgreSQL 场景下很合适的部分索引，直接把 `deleted_at IS NULL` 固化到索引谓词里。
- 索引前缀 `tenant_id` 对应等值过滤，后续 `updated_at DESC, id DESC` 对应排序和稳定翻页。
- 相比全量复合索引，这个部分索引更聚焦于活跃数据，体积通常更小，维护成本也更可控。

副作用与前提：

- 建索引需要额外磁盘空间和后台 I/O。
- 已使用 `CONCURRENTLY` 以降低锁表风险，但创建时间会更长，期间要观察写入压力。

建议 2：为已支付订单计数建立部分索引。

```sql
CREATE INDEX CONCURRENTLY idx_order_paid_shop_created
ON "order" (shop_id, created_at DESC)
WHERE status = 'PAID';
```

原因：

- 当前高频查询固定使用 `status = 'PAID'`，非常适合部分索引。
- 这样可以避免先通过 `shop_id` 命中再去堆表中过滤大量非 PAID 订单。
- `created_at DESC` 能更好支撑“近 30 天”这类时间范围查询。

副作用与前提：

- 如果后续还会频繁统计其他状态，例如 `REFUNDED`、`CANCELLED`，则需要评估是否要建立对应索引，避免索引过多。

#### SQL/ORM 改写建议

建议 3：不要把所有逻辑强行并成一条超大 JOIN SQL，优先改成“主查询分页 + 批量预加载 + 批量聚合”。

原因：

- 这是更适合 ORM 代码落地的方案，风险比一条大 SQL 更低，也更容易保持原有语义。
- owner 查询本身按主键查很快，真正的问题是“按行循环执行”；把它改成 `IN (...)` 批量查询即可。
- paid 订单计数也适合对当前页 shop_id 做一次 `GROUP BY` 聚合，而不是每行单独 `count(*)`。

建议 4：把 `OFFSET` 翻页改成基于游标的翻页。

原因：

- 当前排序键已经是 `(updated_at DESC, id DESC)`，天然适合做稳定游标。
- 游标翻页可以避免深分页导致的无效扫描。

需业务确认：

- 如果前端必须支持“直接跳到第 N 页”，游标翻页会改变交互方式；如果只要求上一页/下一页，这个改法更优。

#### Schema/统计信息建议

建议 5：上线索引后重新采样并观察执行计划。

建议动作：

- 在索引创建完成后执行 `ANALYZE shop;`
- 在索引创建完成后执行 `ANALYZE "order";`
- 对比优化前后的 `actual time`、`Buffers`、扫描路径和 `rows` 偏差

原因：

- PostgreSQL 对统计信息较敏感；如果统计信息滞后，优化器可能仍旧选择次优路径。

### 4. 改写示例

#### 改法 A：主查询改为游标翻页

第一页：

```sql
SELECT id, name, owner_id, updated_at
FROM shop
WHERE tenant_id = $1
  AND deleted_at IS NULL
ORDER BY updated_at DESC, id DESC
LIMIT 20;
```

下一页：

```sql
SELECT id, name, owner_id, updated_at
FROM shop
WHERE tenant_id = $1
  AND deleted_at IS NULL
  AND (
    updated_at < $2
    OR (updated_at = $2 AND id < $3)
  )
ORDER BY updated_at DESC, id DESC
LIMIT 20;
```

#### 改法 B：owner 批量预加载

```sql
SELECT id, email, display_name
FROM "user"
WHERE id = ANY($1::bigint[]);
```

#### 改法 C：订单计数改为一次分组聚合

```sql
SELECT shop_id, count(*) AS paid_order_count
FROM "order"
WHERE shop_id = ANY($1::bigint[])
  AND status = 'PAID'
  AND created_at >= $2
GROUP BY shop_id;
```

#### ORM 层落地示意

```ts
const shops = await prisma.$queryRaw/* 主查询，使用游标翻页 */;

const ownerIds = [...new Set(shops.map((shop) => shop.ownerId))];
const shopIds = shops.map((shop) => shop.id);

const [owners, counts] = await Promise.all([
  prisma.user.findMany({
    where: { id: { in: ownerIds } },
    select: { id: true, email: true, displayName: true }
  }),
  prisma.$queryRaw`
    SELECT shop_id, count(*)::bigint AS paid_order_count
    FROM "order"
    WHERE shop_id = ANY(${shopIds})
      AND status = 'PAID'
      AND created_at >= ${startAt}
    GROUP BY shop_id
  `
]);
```

改写收益预期：

- 请求 SQL 数量可从 41 条降到 3 条左右
- 主查询预计能从 `Bitmap Heap Scan + Sort` 变为更接近索引有序读取
- 订单计数预计能从 20 次重复扫描变成 1 次批量聚合

### 5. 验证步骤

1. 为主查询重新执行 `EXPLAIN (ANALYZE, BUFFERS)`，确认是否不再出现大范围 `Sort`，并观察 `Buffers` 是否明显下降。  
2. 为聚合后的订单计数 SQL 执行 `EXPLAIN (ANALYZE, BUFFERS)`，确认是否优先使用新建的部分索引。  
3. 对比接口层面的单次请求 SQL 数量，目标从约 41 条降到 3 条左右。  
4. 观察 `pg_stat_statements`，重点看该接口相关 SQL 的总调用次数、平均耗时和总耗时占比。  
5. 在接近真实数据量的环境回归列表页，重点看 p95、数据库 CPU、共享块读取和缓存命中变化。  

### 6. 待补充信息

如果还要继续压榨性能，建议补充：

- 当前接口是否必须支持页码跳转
- `tenant_id = 42` 这个租户的真实数据分布是否明显倾斜
- 列表页是否还会加载更多派生字段，例如最近一笔订单金额、未读告警数等
