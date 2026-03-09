#!/bin/bash
cd "$(dirname "$0")/backend"
echo "正在安装依赖（若已安装会跳过）..."
pip3 install -r requirements.txt -q 2>/dev/null || pip install -r requirements.txt -q 2>/dev/null || python3 -m pip install -r requirements.txt -q
echo "正在启动后端，端口 8000..."
echo "看到 Uvicorn running 后不要关闭此窗口。"
uvicorn main:app --reload --host 0.0.0.0 --port 8000 2>/dev/null || python3 -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
