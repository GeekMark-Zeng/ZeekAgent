# Linux 容器命令与 MCP 执行

[返回索引](../README.md) · [进程接口](processes.md) · [任务清单](task-list.md)

版本 9 的隔离会话可使用受控文件工具和 Linux Shell。文件读写仍由服务按工作副本路径执行严格边界检查；任意命令交给本机容器引擎，不回退到宿主执行。Plan 仍不能使用 Shell。

## 安装与配置

Docker SDK 是可选 Python 依赖，Linux 镜像在用户明确安装时下载，均不内嵌进核心 wheel。服务执行期间不拉取镜像、不修改用户 Docker 配置、不安装系统容器引擎。

```sh
uv sync --locked --extra sandbox
uv run zeekagent-sandbox status
uv run zeekagent-sandbox prepare --image python:3.12-slim-bookworm
```

最后一条命令明确下载所选镜像，返回不可变 image ID 和配置片段；将片段合并到用户 config.yaml 后重启核心服务。单独安装 wheel 时在本地 wheel 路径后加 `[sandbox]`，并使用配套 requirements.lock.txt 约束，具体命令见[核心服务说明](../../README.md)。上面的 Python 官方镜像是安装示例，其[构建定义](https://github.com/docker-library/python/blob/master/3.12/slim-bookworm/Dockerfile)提供 `/usr/local/bin/python`；也可明确选择包含该 Python 路径和所需工具的可信自定义 Linux 镜像。每次实际执行绑定 image ID，不使用可漂移的标签。

默认 Windows 使用 `npipe:////./pipe/docker_engine`，Linux/macOS 使用 `unix:///var/run/docker.sock`；Rootless 或 Docker Desktop 的其他本机 Unix socket 通过 endpoint 明确配置。拒绝 TCP/SSH/远程引擎，不读取 DOCKER_HOST 来改变目标。Windows/macOS 的容器引擎须运行 Linux 容器。

```yaml
settings:
  sandbox:
    enabled: true
    image: sha256:replace_with_the_installed_64_hex_image_id
    uid: 1000
    gid: 1000
    memory_bytes: 536870912
    cpus: 1
    pids_limit: 128
    tmpfs_bytes: 67108864
    heartbeat_seconds: 2
    lease_seconds: 15
```

image 示例需替换为真实 ID。POSIX 默认 uid/gid 采用本机用户 ID（root 情形回退到 1000），Windows 默认为 1000；用户可设置与工作副本可写权限相符的非 root 身份。服务不会递归改变原项目的权限来绕过挂载问题。

## 当前执行边界

- 仅挂载当前工作副本为 `/workspace`，不挂载主项目、用户数据目录、凭据、共享 Git 管理目录或 Docker socket。临时目录有大小限制，镜像根目录只读，无宿主设备和端口映射。
- 容器目前使用 `network=none`。Agent 可经已实现的 web_fetch/web_search 进行逐目标授权的网络读取；Shell 内部的受控外连代理仍待完成，此阶段不把无网络执行器等同完整容器出口交付。
- PID 1 是随核心包提供的监督代码，启动非 root 子命令。只保留监督所需的 SETUID/SETGID/KILL 能力，禁用新权限；子命令不接收模型或搜索凭据。读取主服务的私有心跳文件由 root 监督器完成，子命令不能续租。
- 监督器使用单调时钟执行超时和租约；主服务退出或无法续租后，容器监督器退出并终止该 PID namespace 内的后代。正常命令结束也不能留下后台后代。
- SDK 请求在线程中有界执行；输出按 stdout/stderr 分流，超量或停止时终止容器。清理等待所有输出读取线程收束；清理失败保留未知 Operation，不能盲目重试。后台命令仍使用现有 Process ID、查询、停止和产物接口。
- 工作副本文件权限上限必须允许写入；workspace_full 下隔离命令不额外要求高危确认，workspace_readonly 自动级别可提出普通审批，但不能越过硬上限。批准后仍检查实时配置和代次。宿主命令的逐次审批规则保持独立。
- 启动核对只移除同时匹配服务标记、持久 Operation 和 environment_id 的遗留容器。移除容器不能确认先前文件效果，原未知操作继续等待核对。引擎不可用时存储/API 仍可启动，health/capabilities 返回 sandbox_unavailable，且不宣称隔离后端可用。

## 原生复用与验证

### 持久 stdio MCP

`StdioConnectionConfig.execution_mode=isolated` 使用同一受信任 Linux 镜像，通过 Docker 的双向 attach 流承载原生 MCP ClientSession/MCPAdapter。启动仍归属持久连接 Job，先审核镜像、命令、环境变量引用和挂载范围，再创建容器。只解析服务器显式声明的环境变量，不继承主服务的其他凭据；Docker 日志关闭，协议帧、消息及 stderr 均有字节限制。

`workspace_access` 默认 `workspace_readonly`。显式 `workspace_full` 可挂载当前会话副本读写，但不能越过 Plan、Agent 或用户/项目只读硬上限；工具的只读提示不能放宽挂载权限。无工作区会话使用独立空目录。`cwd` 仅接受 `/workspace` 内部路径；容器身份由服务生成，不能由客户端指定或复用其他环境。

连接绑定已审核的不可变镜像、目录身份、工作副本和挂载方式。启动、每次协议发送及心跳续租时重新核对当前授权；变更目标需先关闭再连接。退出、撤销、输出超限和启动取消均收束双向流及容器资源。下一轮会话模式调整不会追溯改变当前 Run 冻结的模式。

可写 MCP 调用与服务文件写入共用会话锁。不过持久进程也可能在调用之外修改文件，因此只要可写连接仍存活，就不发布新的精确消息文件锚点或稳定验证快照；分叉预览要求选择已保存边界。连接关闭后，后续安全边界可以重新采集。只读挂载不受此限制。

当前 MCP 容器也使用 `network=none`。这里实现了隔离 stdio 传输，按目标授权的容器网络出口仍属于未完成工作。

核对两个 LangChain MCP 后确认，[ShellToolMiddleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in#shell-tool-4) 的持久 Shell 目前不支持人工中断；[DockerExecutionPolicy](https://reference.langchain.com/python/langchain/agents/middleware/_execution/DockerExecutionPolicy) 也不负责本服务的持久进程、租约与跨平台挂载约定。因此 Agent/工具/审批仍复用 create_agent 和 LangGraph interrupt，容器生命周期使用 [Docker SDK 公开 API](https://docker-py.readthedocs.io/en/stable/containers.html) 的薄适配；不复制 Agent 循环，不引入 Deep Agents。

已安装并锁定 Docker SDK 7.2.0，验证真实 SDK 的创建请求序列化、模拟引擎生命周期及原生模型工具调用。当前 Windows 环境没有运行中的容器引擎，安装诊断已实际验证；真实挂载、非 root 权限、网络隔离和失联租约测试保留为显式外部测试，不写成已通过。

```sh
# Set ZEEK_TEST_SANDBOX_IMAGE to an already installed immutable image ID first.
uv run pytest tests/integrations/test_container_external.py -q
```

这些测试不下载镜像；未设置环境变量时明确跳过。完整 V1 仍须完成容器出口代理、跨平台真实运行与其他任务清单验收。
