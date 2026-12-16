## OpenCode 用户先看这里

解压安装版 ZIP，保留现有 0.5.30 或 0.6.0 目录。完整包用户可进入 source/vfl-skill-suite-v0.6.1 使用同样的命令。旧运行目录仍用原版本收尾。

### 1　一次安装

使用 Python 3.10+。在解压目录中执行，替换项目路径。也可把这段交给已有 OpenCode 窗口执行。Windows 可将 python3 换成 py -3。首轮建议用公司允许的测试项目，须已配置内网模型。

```sh
python3 install_opencode.py --project "/path/to/project" --check
python3 install_opencode.py --project "/path/to/project"
```

安装器只调用 opencode --version 检查主版本，向项目 .opencode/skills/ 放入五个技能，向 .opencode/agents/ 放入 vfl-auditor.md。它不修改模型、密钥或全局设置。V1 和 V2 分别使用相应的权限模板。重名时停止，不覆盖旧版。公司封装命令可用 --exe 指向实际可执行文件。手动安装也可复制五个目录，并将 vfl-workflow/assets/worker-v1.md 或 worker-v2.md 按实际版本复制为 .opencode/agents/vfl-auditor.md。请检查全局目录没有同名旧技能。

### 2　继续用熟悉的窗口

在项目根目录重新打开 OpenCode，保持平时使用的主 Agent。vfl-auditor 专供逐包调度，请勿将它选为主窗口 Agent。用 /models 核对完整内网 provider/model 标识。新命令的默认模型可能与当前窗口不同。把下文的占位词换成实际标识，也可事先设置 VFL_OPENCODE_MODEL。无需另配 API Key。

**只做兼容性检测**　可直接发送以下文字。

> 使用 vfl-workflow 做 OpenCode 兼容性自检。先执行 doctor，再用内网模型 PROVIDER/MODEL 执行 probe。只测两次合成请求，不读取 Excel。返回是否通过和停止原因。

**试跑随包样例**

> 使用 vfl-workflow 和内网模型 PROVIDER/MODEL，通过 OpenCode 独立会话评审 .opencode/skills/vfl-workflow/assets/DEMO.xlsx。运行目录用 work/demo01。完成后给我 HTML 报告和覆盖统计。不要加载整表，不直连 API。

检查 G4 和 G8 是否被识别为 MODE=1 的写入权限冲突。G5 的条件是 MODE=0，G9 只有说明，应单独提示。样例只检查基本链路，不能据此推断真实项目检出率。

**正式评审**

> 使用 vfl-workflow 和内网模型 PROVIDER/MODEL，按原表头规则只读评审 ./xxx.xlsx。请用 OpenCode 逐包独立执行完整队列，目录用 work/r01。中断后沿用该目录续跑。只汇报进度、检索限制、阻塞与报告路径，不能隔离时保留进度，不直连 API。

### 3　必要时在终端诊断

下列命令均从项目根目录执行。替换模型名，按需使用。review 包含自动探测，独立 probe 仅用于检查环境。每次启动存在待发任务的 review 会先执行两次合成请求。--limit 默认 1，按正式尝试计数，不含探测。0 为完整队列。--report 可在达到批数限制时也导出报告。

```sh
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py doctor
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py probe --model PROVIDER/MODEL
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --model PROVIDER/MODEL --run work/r01 --source ./xxx.xlsx --limit 1 --report
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --model PROVIDER/MODEL --run work/r01 --limit 0
python3 .opencode/skills/vfl-workflow/scripts/vfl_batch.py --run work/r01 status
```

需要更大批次时，首次 review 加 --profile .opencode/skills/vfl-workflow/assets/batch-profile-wide.json。续跑不要再带 profile、mapping、aliases 或 reuse。只有状态和简短诊断回到主窗口。完成后查看 work/r01/report/review.html。进程运行中可查 status。正常退出后 last-dispatch.json 留存本次摘要。并发写入被拒时先查原进程，锁随进程退出释放，不要删除锁文件。

### 调用边界与限制

- 调度器从当前项目执行 opencode run --format json --model 指定模型 --agent vfl-auditor。每次通过 stdin 发送一包，禁止使用续接参数。仅接受带会话 ID 的受支持 JSON 行事件。探测校验两个随机回显值和不同的会话 ID。会话 ID 仅能检验可见的会话区分，无法证明服务端内部实现或实际模型路由。
- 每包单独启动 OpenCode，耗时和费用取决于内部部署。CLI 另有系统提示、工具和推理消耗。配置中的输出 token 用于任务规划，CLI 的实际生成上限由公司环境决定。新窗口沿用项目配置，工具权限、插件、日志及会话留存仍由 OpenCode 管理。模板请求禁止工具使用，检测到工具事件会停止提交。事件检测无法撤销已发生的操作。请只在可信项目及公司的受控环境内运行，确认工具及分享策略生效。
- 版本、参数、会话或 JSON 格式不兼容时暂停。已建队列可用 vfl_batch.py 的 next / submit 交接。详细诊断和原生子任务操作见 [OpenCode 指南](vfl-workflow/references/opencode.md)。不直接连接备用服务。没有提供专用 Codex 调度器。
- 本地工作簿、数据库与 HTML 含原始数据，报告可能包含 H+。向 CLI 提交的正文取自 B–G。主窗口只需 Excel 文件路径。禁止在对话内粘贴密钥或整表。
- 参考 [OpenCode CLI](https://opencode.ai/docs/cli/)、[模型选择](https://opencode.ai/docs/models/)、[Agent](https://opencode.ai/docs/agents/)、[权限](https://opencode.ai/docs/permissions/) 和 [Skills](https://opencode.ai/docs/skills/)。企业封装以实际探测为准。

## 其他宿主、离线和 API 模式

以下沿用文件队列和直连模式，使用新 RUN，示例工作目录为解压根目录。OpenCode 自动调度请直接使用上文 review，无需事先 plan。
