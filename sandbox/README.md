# 固定费求解的隔离测试

此功能只面向本机 Linux 容器。使用前先核查 Dockerfile、runner.py 和本机 Docker 上下文。镜像构建需要网络下载基础镜像和依赖。动态执行阶段禁用网络，不挂载项目、宿主机目录和 Docker 控制接口。

在仓库根目录构建专用镜像。

```sh
docker build -t mm-agent-sandbox:0.1 sandbox
docker image inspect mm-agent-sandbox:0.1 --format '{{.Id}}'
```

使用测试环境和本仓库提供的固定测试程序完成验收。以下命令只对合成数据和固定测试程序授权，不调用模型。

```sh
python -m pip install -e ".[dev,model]"
MM_AGENT_TEST_DOCKER=1 python -m pytest -q -m docker
```

PowerShell 使用 `$env:MM_AGENT_TEST_DOCKER="1"` 后执行 `python -m pytest -q -m docker`。测试从当前安装的 Agent 创建干净的运行目录，检查正常授权、重复恢复、拒绝、变更、镜像缺失、容器隔离和超时。测试尚未通过时请仅审阅草稿。

```sh
mm-agent demo fixed
mm-agent inspect RUN_ID
mm-agent resume RUN_ID
```

- 本次批准绑定运行编号、版本、程序、输入、依赖、镜像 ID、输出格式、资源限制和超时。只有显式匹配该版摘要才允许启动。切换版本需要另一次确认。
- 默认仅允许本地 Docker 套接字。限制为 1 CPU、512 MB 内存、48 个进程、只读根目录、32 MB 临时空间和 25 秒墙钟时间。容器以 65534 运行，丢弃所有 Linux capabilities，使用 no-new-privileges。
- 输入通过标准输入传入。标准输出限 65,536 字节，必须仅含 flow 和 cost 两个字段。流量按原行序排列，数值须有限。宿主机独立核对流量和费用。
- 缺少引擎或镜像时只保存草稿。镜像被换掉、超时、结果非法或重复使用旧授权时停止执行。超时会尝试终止并清理对应的临时容器。若 Docker 服务本身失联，请检查 `docker ps -a` 中的 mm-job 前缀容器。

容器共享内核，仍应人工检查完整程序。不能把本实现作为不可信多租户代码运行服务。参阅 [Docker 隔离机制说明](https://docs.docker.com/engine/security/)和[项目安全说明](../SECURITY.md)。
