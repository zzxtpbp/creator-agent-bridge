# 合作任务核对表

| 对象 | 分类 | 证据 | 下一步 |
|---|---|---|---|
| screen01 | 可推进 | 命中 c1, c2 | 核对候选名单 |
| i1 | 可推进 | queued | 已入队，等待投递回执 |
| i4 | 可推进 | failed/drain_budget_exceeded | 需重试，由投递服务下轮重试，勿重复建批 |
| i9 | 可推进 | sent | 服务端记录已发送，送达待核实 |
| p1/2/c2 | 需补信息 | duplicate/duplicate_email | 查原记录，本行去重 |
| p1/3/c3 | 需补信息 | skipped/no_email | 核对跳过原因或补齐证据 |
| p1/4/c1 | 需补信息 | duplicate/duplicate_in_request | 查原记录，本行去重 |
| thread1 | 需补信息 | 交付项不匹配 | 逐项核对 |
| i2 | 需补信息 | skipped/no_email | 核对跳过原因或补齐证据 |
| i3 | 需补信息 | duplicate/duplicate_email | 查原记录，本行去重 |
| i8 | 需补信息 | missing_field | 核对输入和服务端记录 |
| p1/1/c1 | 需人确认 | planned | 请在后台核对名单和正文后确认 |
| i6 | 越权拒绝 | 401 | 重新认证后再查 |
| i7 | 越权拒绝 | 403 | 请归属人核对权限 |
| i5 | 成本受限 | 429 | 调用方按 Retry-After 退避 |
