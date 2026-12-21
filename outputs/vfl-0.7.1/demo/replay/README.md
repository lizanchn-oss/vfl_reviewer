# 合成故障样例

两个子目录均只供回放，故意仅包含合成评审数据库和分段回复。创建时的临时目录已经失效，运行工具无需访问该目录。请勿用于续审。

在完整包的解压根目录执行下面的命令。只需要 Python 3.10 或以上和标准库。两个版本应各定位一处 EMPTY_EVIDENCE，旧版当时重派 26 个判断，新版只重派 1 个。可对照上级 demo 目录中的 replay-0.7.0.json 和 replay-0.7.1.json。

~~~sh
python3 source/vfl-skill-suite-v0.7.1/vfl-workflow/scripts/vfl_diagnose.py --run demo/replay/0.7.0 --details
python3 source/vfl-skill-suite-v0.7.1/vfl-workflow/scripts/vfl_diagnose.py --run demo/replay/0.7.1 --details
~~~
