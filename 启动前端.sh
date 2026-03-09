#!/bin/bash
cd "$(dirname "$0")/frontend"
echo "正在安装依赖（若已安装会跳过）..."
npm install
echo "正在启动前端，端口 3000..."
echo "看到 Local: http://localhost:3000/ 后，用浏览器打开该地址。"
npm run dev
