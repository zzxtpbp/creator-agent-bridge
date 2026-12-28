# agent_bridge · 品牌达人合作核对工具

Python 3.9+，仅标准库。以仓库根目录为工作目录。所有联系人、交付项与状态均为本地模拟数据，无外部网络调用或真实投递。文件采用 UTF-8。

## 运行和检查

```powershell
python -B -m unittest discover -s agent_bridge -v
python -B agent_bridge/agent_bridge.py
Copy-Item agent_bridge/report.md .
Copy-Item agent_bridge/errors.log .
```

默认输入目录 agent_bridge/fixtures，可把另一目录作为第一个位置参数。每次运行重建子目录报告及日志。根目录文件是同一份输出副本。以下结果由 AI 辅助在本地执行并检查，未使用生产环境。

```text
rows=15 errors=4
```

16 项测试通过。相同输入两次报告的原始字节一致。预设错误分别是 429、401、403 和缺失字段。另有损坏 JSON 测试在独立的临时目录中执行。

### 报告摘录

| 对象 | 分类 | 证据 | 下一步 |
|---|---|---|---|
| i4 | 可推进 | failed/drain_budget_exceeded | 需重试，由投递服务下轮重试，勿重复建批 |
| i2 | 需补信息 | skipped/no_email | 核对跳过原因或补齐证据 |
| i3 | 需补信息 | duplicate/duplicate_email | 查原记录，本行去重 |

## 本地数据约定

fixtures.json 的 creators、projects 和 threads 模拟只读服务端数据。records 数组按输入顺序处理，包含 id 和 tool + params、status 或 http。额外的 JSON 文件也可以直接是记录数组。工程把命令行输入看作受信测试夹具。模型仅能传工具参数，不能构造模拟服务端目录和回执。异常按文件和记录隔离。输入有未知字段时拒绝覆盖身份或邮箱。

- 默认只返回能联系的达人，按 creatorId 字符串升序稳定排列。地区 Global、语言 all 为通配符，keyword 按名字做大小写无关的包含匹配。
- 按去重后的有效地址计上限，按输入顺序保留原因。邮箱仅做首尾空白和大小写归一化，未做第三方验证。planned 仅表示待审核，规划器不会调投递接口。
- 交付校验仅检查对齐。带交付 ID 时逐项核对，纯位置数据按长度对齐。不写订单。
- call_tool(tool_name, params) 是网关替换点。测试用 run(source, destination, tool=...) 注入模拟调用。实际接入由可信网关做授权、校验 Schema 和计费检查，再向白名单 HTTPS 服务请求。客户端不保存服务端凭据。线上集成、投递和计费留给获授权的环境验证。
