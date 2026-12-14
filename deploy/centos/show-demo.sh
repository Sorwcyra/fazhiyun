#!/usr/bin/env bash
set -eu
cd /opt/fazhiyun
echo '1. CentOS / Docker'
cat /etc/centos-release
docker compose version
docker ps --filter label=com.docker.compose.project=fzy --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
echo '2. Project storage'
docker inspect --format '{{.Name}} {{range .Mounts}}{{.Destination}} {{end}}' fzy-mysql fzy-redis fzy-qdrant fzy-minio fzy-openviking-1
echo '3. Health'
ip=$(sed -n 's/^FZY_BIND_IP=//p' .env | tr -d '\r')
for endpoint in 1933/health 18080/health 18081/health 6333/collections; do
  printf '%s  ' "$endpoint"
  curl --max-time 5 -fsS "http://$ip:$endpoint" || printf 'unavailable'
  echo
done
echo '4. Resource usage'
free -h
df -h / | tail -n 1
