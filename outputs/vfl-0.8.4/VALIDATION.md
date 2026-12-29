# VFL 0.8.4 验证报告

## 已通过的验证

- 从标准 ZIP 解压，加载同版测试后运行自动化回归，435 项全部通过。详情见 tests.log。包含 17 项本版新增测试及 17 项 0.8.3 定位保护测试。历史回归全程禁止真实桌面弹窗，新增宿主流程测试单独解除静默并替换桌面入口，使用真实调度器和合成回执。
- CodeAgent 与 OpenCode 原生入口分别走完从合成探测到 finished 的流程。验证默认自动打开、offline 与 never 跨轮保留、重复触发去重、仅导出和阶段报告不弹窗、无法启动时已验收结果仍为 finished。
- 独立 Python 服务实际在本机回环运行。验证服务启动、超时和权限拒绝处理、页面确认、错误会话拒绝、文件版本变化拒绝、无可用目标、浏览器打开失败及二次降级。report-open.json 不含本机访问地址或令牌。
- 真实 Chrome 验证安装目录和便携启动器两条路径。测试由浏览器驱动接替默认系统浏览器调用。父进程退出后仍能读取服务状态，页面初始化后确认加载，未点击时没有 goto 请求。模拟失联时点击 G4 回到快照。测试中未启动真实 Excel。
- 另一组 Chrome 测试模拟 Excel 接口，验证 G4、G39、拒绝、停止和离线回退。browser-checks.log 中 HTTP 409 是预期拒绝。report-preview.png 为启动后、点击前的浏览器页面。coordinate-preview.png 为模拟复用状态。离线版桌面、窄屏、键盘、检索、备注及三档报告验证通过。
- 五个技能通过 skill-creator 校验。两份旧版合成报告均可重新渲染且 JSON 内容不变。所有样例核实原表摘要、HTML、Excel 清单及工作簿绑定。五组评审对照见回归对照.md 和 coverage-comparison.json。

## 验证边界

当前开发环境为 macOS，没有 Windows 桌面 Excel、公司内网 CodeAgent 或 OpenCode 实例。没有实测 Windows CMD、默认浏览器关联、Windows 后台进程策略和 Excel COM，未对真实公司 VFL 做操作。保留未保存正文、拒绝正在编辑或同名冲突、实例复用等使用模拟接口验证。底层 Excel 操作代码与 0.8.3 逐字节相同。

建议在 Windows 演示包中先运行 Check-Auto.cmd，再用原生 Agent 对合成表做一次完整试验。按随包指南确认用户未保存内容保留、终端返回后页面可用以及公司允许本机浏览器联动。若系统或宿主限制启动，仍可在 report 目录中查看离线报告或手动重开。

## 测试重现

完整包 source 中包含测试。自动化测试使用开发环境的 openpyxl，浏览器测试使用 Node.js、Playwright 和本地 Chrome，YAML 校验使用临时目录中的 PyYAML。这些均非技能运行依赖。正式桌面增强模式使用 Windows、本机 Python 3.10+ 标准库、桌面 Microsoft Excel 及浏览器。

在源码根目录设置 VFL_OPEN_REPORT=never 后运行 python3 -m unittest discover -s vfl-workflow/tests -v。对照上一版时运行 tests 下的 benchmark_082.py，并传入 0.8.3 skills-only ZIP 和新的样例输出目录。browser_084.cjs 接受演示目录及可选截图路径，测试过程中不调用 Excel。
