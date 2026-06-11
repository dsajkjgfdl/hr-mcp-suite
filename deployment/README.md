# Deployment Notes

DeerFlow 的 Docker Compose 文件仍由 `/opt/deer-flow` 维护：

```text
/opt/deer-flow/docker/docker-compose.yaml
/opt/deer-flow/docker/docker-compose.hr-boss.yaml
/opt/deer-flow/deployment/hr-boss/.env
```

本目录只保留 HR MCP Suite 自身需要的补充说明。不要在这里复制另一份 Compose 配置，避免服务器部署入口分叉。
