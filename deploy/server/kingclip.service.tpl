[Unit]
Description=KingClip MOBA 高光自动剪辑 Web 服务
Documentation=https://github.com/CodeWithGuitar/kingclip-
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=kingclip
Group=kingclip
WorkingDirectory=__APP_DIR__

# 关键：PORT 必须设置，否则服务会绑定到 localhost 且 cookie 不带 secure
Environment=PORT=__PORT__
Environment=KINGCLIP_DATA_DIR=__DATA_DIR__
Environment=PYTHONUNBUFFERED=1
EnvironmentFile=-/etc/kingclip/kingclip.env

ExecStart=__APP_DIR__/.venv/bin/python -m kingclip web --no-browser

# OCR 与 FFmpeg 都是 CPU 密集任务，异常退出后必须自动拉起
Restart=always
RestartSec=5

# 停机时给正在跑的剪辑任务留出收尾时间
TimeoutStopSec=30
KillSignal=SIGTERM

StandardOutput=journal
StandardError=journal
SyslogIdentifier=kingclip

# 基本加固：只允许写数据目录与临时目录
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true
ReadWritePaths=__DATA_DIR__

[Install]
WantedBy=multi-user.target
