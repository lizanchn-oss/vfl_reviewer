# VFL Skill Suite 0.8.2 交付验证

推荐把纯 Skill 包的五个 vfl- 文件夹安装到宿主技能目录。升级前将旧版移出加载路径，未结束任务留在原版本完成。使用 Python 3.10+ 及 SQLite。原生入口省略档位时执行轻度评审，OpenCode 选择异步。CodeAgent 等宿主由主代理按逐组完成通知能力选择。文件队列、直接调用接口和 ACP 仍使用原有业务流程。详见[使用指南](原生子代理使用指南.md)。

## 直接体验

[问题核对网页](demo/guide/review.html)与[定位清单](demo/guide/VFL-locations.xlsx)、[合成源表](demo/guide/DMA-Review.xlsx)在同一个目录。打开网页可见相隔 35 行的写入权限冲突。点击两侧地址可检查 G4 和 G39。选择父子问题可以核对 G12 和 E3。点击清单的 F 列可请求桌面 Excel 打开原文件对应坐标。其他样例中的 Excel 在报告上一级，请先将清单复制到工作簿旁。

已有评审只需取 review.json，使用新版渲染脚本和全新输出目录。保留原结论、档位和限制。网页、清单、备注、整个报告和工作簿均按内部资料保管。Excel 文件名、工作表、行号须保持一致。旧版未保存的信息无法从 HTML 生成器恢复。

## 验证记录

- 401 项自动化测试通过。涵盖默认轻度、自动选择交付模式、异步拒绝误关整轮、其他组在途时单组补位、吞吐回调、内存与限流、慢包只拆一次、引用校验、离线回放和定位清单。见 [tests.log](tests.log)。
- 初版 0.5.30、0.8.1 及新版安装包里的表头基线、Excel 解析和数据读取文件逐字节一致。0.8.1 的档位筛选、检索、校验契约未改变业务逻辑。5 个技能的 YAML、ZIP 内容、CRC、清单 SHA256、网页数据及 Excel 地址见 [release-checks.log](release-checks.log)。
- [浏览器检查](browser-checks.log)在断网 Chrome 中运行，覆盖分组筛选、两处冲突高亮、关联坐标、父级、返回原问题、备注和导出、手机宽度与三档 661 行报告。定位清单用 openpyxl 读取，验证外部目标、工作表、引号转义、地址及无公式。没有在公司桌面 Excel 中实点链接。桌面安全策略可能阻止跨文件跳转，网页可复制地址手动定位。
- 已用 0.8.1 轻度样例的 review.json 免重评重建新页面，保留 676 条记录、16 条模拟意见。旧版已关闭报告目录的分通道耗时分析可运行。
- 仅使用合成表和模拟回执。没有公司原始表或内部模型服务。[性能对照](回归对照.md)给出范围、并发和启动开销的边界。页面内置的数据可包含原表 H 列之后的可见值，勿向外发送。

## 从完整包复现

完整测试另需 openpyxl、Node.js。浏览器交互脚本需要 Playwright，可通过 CHROME 和 PLAYWRIGHT 指定本机安装位置。测试请使用新的输出目录。

~~~sh
python3 -B -m unittest discover -s source/vfl-skill-suite-v0.8.2/vfl-workflow/tests -v
python3 -B source/vfl-skill-suite-v0.8.2/vfl-workflow/tests/demo_082.py sample
python3 -B source/vfl-skill-suite-v0.8.2/vfl-workflow/tests/benchmark_082.py baseline/vfl-0.8.1/vfl-skill-suite-v0.8.1-skills-only.zip new-levels
python3 -B source/vfl-skill-suite-v0.8.2/vfl-workflow/scripts/vfl_timing.py demo/levels/light/native-report
python3 -B source/vfl-skill-suite-v0.8.2/vfl-workflow/scripts/render_html.py demo/guide/review.json regenerated/review.html
node source/vfl-skill-suite-v0.8.2/vfl-workflow/tests/browser_082.cjs .
~~~
