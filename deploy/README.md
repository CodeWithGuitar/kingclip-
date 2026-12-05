# KingClip 部署目录

只包含运行所需源码，不含模型、样本视频与本地运行数据。

启动：`python -m kingclip web --no-browser`（监听 $PORT，绑定 0.0.0.0）


## 媒体文件持久化

云端必须把 KINGCLIP_DATA_DIR 设置为应用挂载的持久化磁盘目录，例如 /var/lib/kingclip。
不要把它指向容器临时目录，否则服务重新部署或重启后，原片与成片可能无法恢复。
