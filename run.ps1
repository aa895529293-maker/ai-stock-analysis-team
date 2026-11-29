# 多智能体投研系统 - PowerShell 启动器
# 解决 Windows 下 Python stdout 默认 GBK 导致的乱码问题

$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

# 透传所有参数到 run.py
& python @args
