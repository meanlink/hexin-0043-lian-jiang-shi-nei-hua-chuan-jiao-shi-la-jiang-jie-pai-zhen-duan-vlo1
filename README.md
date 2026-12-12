# 练桨 · 室内划船教室拉桨节拍诊断

松湄社区划船教室有两组匿名练习班。教练以前按模拟测力和滑座位置抄写动作段，漏掉一个时间点就可能把未传完的段当成抢拍，动作相近的片段难以按整圈比较，补练卡也缺少签收记录。练桨接收合成练习波形，按圈区分回位时间过短、正常划程和未完成划程，再把补练卡交给另一位教练签收。接口记录组号和台架数值，没有参与者身份字段。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:18472/health
docker compose exec -T backend python -m scripts.seed_demo
```

HTTP 网关、直连 API、数据库宿主端口分别为 `18472`、`19472` 和 `17972`。通过 `/openapi.json` 查看接口。Nginx、FastAPI、Python worker、PostgreSQL、Redis 均有健康检查。宿主端口、`JWT_SECRET`、`DB_PASSWORD` 和 `SEED_DEMO` 在 `.env` 配置。

| 角色 | 演示密码 | 业务权限 |
|---|---|---|
| operator | `operator-hexin-demo` | 建训练段、登记波形、提交诊断、派发补练卡 |
| admin | `admin-hexin-demo` | 验证并签收待办补练 |
| viewer | `viewer-hexin-demo` | 查看组号、动作序列、划程判定和签收 |

## 练习段剧本

1. 09:00，查看 `GROUP-PINE`，回位基准为两刻。
2. 09:10，登记训练段 `SIM-PINE-043` 的 16 个模拟时间点。第 5 刻漏传，封段接口会列出缺点。
3. 09:11，补齐缺点后封段。worker 从 48 个标注波形拟合转移和发射表。
4. 09:12，动作路径包含短回位、正常划程和断开的抓桨。正常划程无法派发补练。
5. 09:14，给短回位窗口开“回位等待”补练卡，由另一位账号核对并签收。
6. 09:24，另一段样本数量完整但只包含拉力中段，无法形成起止上下文，留档为不可诊断。

## 整课分趟与分段的登记

教练可以一节课（`session_code`）按组、按趟（`run_no`，这趟共 `piece_count` 段）和段序（`piece_index`）分别登记，每段各自封段。`POST /segments` 带上这四个字段即登记为整课的某一段；也可以先 `POST /sessions` 建课，再用 `POST /sessions/{code}/groups/{crew}/runs/{run}/pieces` 登记。段可以乱序到达，同一趟的全部段封完后才由 worker 一次性解码：段首尾跨桨的抓桨和回位仍算在同一桨里，所以分段登记与整趟一次封段得到完全相同的结论，段尾不会再被误判为正常，半桨切段也不会再报无法诊断。

未收齐的趟在 `pending_runs` 里列出缺哪几段，不计入本课统计；收齐并诊断的趟才算。`GET /sessions/{code}/groups/{crew}` 返回该组每趟在哪几桨抢拍，`GET /sessions/{code}/runs/{crew}/{run}` 返回单趟逐桨结论，`GET /segments/{id}` 也会带出所属趟的上下文。同一节课两组各 6 趟、每趟 2 段共 24 段连续封完后，按组查到齐 12 趟的抢拍桨次通常在 1 秒内完成。

## 点名与加练

`POST /sessions/{code}/roll-call` 由教练提交点名。系统先比“本课有抢拍的趟数”，多者入选；打平时再比“单趟最长连抢桨数”，长严格更长者入选。两项都相同、或两组都没抢拍时留空（`selected_group` 为 `null`，原因见 `reason_code`）。入选组的理由写在 `reason`，两组判定依据的快照保存在 `basis` 与 `comparison`。

一节课只保留一份加练安排：并发点名由课行锁串行化、`session_assignments` 主键兜底，先到的一份生效，后到的调用原样返回。晚到的记录可以补齐某趟并补全实时结果，但按课回查仍看到点名当时的安排与两组判断依据（`basis`），不会被后来的数据改写。

## 模型与接口

`POST /segments` 固定长度，`/segments/{id}/ticks` 追加唯一时刻，`/seal` 拒绝任何缺编号的训练段。两个模拟通道离散成 6 类，五态离散隐马尔可夫模型从标注序列计数、加平滑并估计初始分布、转移概率和发射概率。Viterbi 在对数域求完整最优路径，不用阈值直接指派动作。每次解码保存参考 SHA-256、最优路径对数似然和按圈结论。相关阈值只用于教室模拟和补练登记。

`GET /groups/{code}` 和 `GET /segments/{id}` 查看分组、动作路径、补练卡与签收。补练由 `/lesson` 绑定异常划程起点，`/acknowledge` 记独立账号。整课相关状态与枚举在 050 的 SQL 迁移和 `backend/domain/session_runs.py`、`selection.py`，角色使用 `core/access.py`。可安装 `backend/requirements.txt`，配置数据库和 Redis 后从 `backend/` 启动 `uvicorn main:app` 和 `python -m core.queue_worker`。单元测试：`cd backend && python -m pytest tests -q`。许可证见 `LICENSE`。
