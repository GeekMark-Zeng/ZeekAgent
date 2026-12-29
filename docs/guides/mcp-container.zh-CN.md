---
status: current
reviewed: 2026-12-29
---

# 在 Linux 镜像中运行隔离的 MCP 服务

[English](mcp-container.md) · [使用手册](../README.zh-CN.md)

这条路径适用于安装在受信任 Linux 镜像中的 stdio 服务。镜像由 [CoreService](core-service.zh-CN.md) 的用户配置指定。工作区不能启用引擎、修改引擎地址或授予主机执行权限。

**适用范围**　下文分为 MCP 服务与工作区命令两条路径。前者让工具在指定镜像里提供服务，后者在快照上执行命令，写回规则不同。本文末尾列出了尚未在真实引擎上验证的部分。

| 想做什么 | 阅读位置 |
| --- | --- |
| 确认本机是否可用 | [检查引擎与镜像](#检查引擎和镜像) |
| 尝试一次只读调用 | [配置测试环境](#配置测试环境) → [审批和验证](#审批和验证) |
| 开放有限网络 | [按需启用网络](#按需启用网络) |
| 在容器执行开发命令 | [工作区命令](#工作区命令) → [验证范围](#验证范围) |

## 准备镜像

本机需要已运行的 Docker 兼容 Linux 引擎，提供 v1.43 API。Windows 使用 `npipe:////./pipe/docker_engine`，Unix 使用 `unix:///var/run/docker.sock`。服务不会启动引擎或拉取镜像。最终镜像应包含已核准的 MCP 程序，不声明数据卷，支持在只读根文件系统中以非特权用户运行。

以下示例在 Linux 构建阶段编译 [Rust 守卫](../../adapters/containers/native/src/bin/zeekagent-mcp-guard.rs)。将仓库根目录用作构建上下文，把示例的两个基础镜像替换为预先加载的受信任 Linux 镜像。请使用较新的 Rust 编译器，选择架构一致、系统库兼容的运行镜像。守卫只依赖 Rust 标准库。

~~~dockerfile
FROM local-approved-rust-builder AS guard
WORKDIR /build
COPY adapters/containers/native/src/bin/zeekagent-mcp-guard.rs src/bin/
COPY adapters/containers/native/src/container/guard.rs adapters/containers/native/src/container/relay.rs adapters/containers/native/src/container/export.rs src/container/
RUN ["rustc", "--edition", "2024", "-O", "-Dwarnings", "src/bin/zeekagent-mcp-guard.rs", "-o", "/build/zeekagent-mcp-guard"]

FROM local-approved-mcp-runtime
COPY --from=guard --chmod=0555 /build/zeekagent-mcp-guard /usr/local/libexec/zeekagent-mcp-guard
LABEL org.zeekagent.mcp.guard="1"
~~~

如果需要经过审批的网络访问，在最终阶段加上 `LABEL org.zeekagent.mcp.proxy="1"`。通过受控流程构建镜像后，使用 `docker image inspect --format '{{.Id}}' your-local-image` 查看已安装的镜像。请保留完整的镜像 ID，格式为 `sha256:` 加 64 位小写十六进制字符。此处不能使用标签或镜像仓库摘要。

## 检查引擎和镜像

~~~powershell
npm run core:cli -- sandbox status
npm run core:cli -- sandbox prepare --image your-local-image
~~~

第二条命令检查本机镜像并输出配置片段。需要工作区命令时加 `--command`，需要受控转发时加 `--routed`。只有在命令行显式提供 `--pull` 才会向所选镜像仓库请求下载。使用前核对来源并固定标签或摘要。这些命令不会改写 Studio 设置。

## 配置测试环境

将以下设置合并到用户配置目录的 `config.yaml`，用已安装的镜像 ID 替换示例值，保留其他配置。

~~~yaml
settings:
  sandbox:
    enabled: true
    image: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
~~~

将下面的服务项合并到同一目录下的 `mcp.json`。把可执行文件改为镜像中的绝对路径，参数逐项填写。需要凭据时可显式引用环境变量，例如 `"env": {"API_TOKEN": "$PROJECT_TOKEN"}`，并确保服务进程能读取该变量。

~~~json
{
  "schema_version": "1.0",
  "mcpServers": {
    "project-tools": {
      "enabled": true,
      "transport": "stdio",
      "execution_mode": "isolated",
      "command": "/usr/local/bin/project-mcp",
      "args": [],
      "env": {},
      "cwd": "/workspace",
      "workspace_access": "workspace_readonly",
      "network_targets": []
    }
  }
}
~~~

守卫与工具使用不同的非 root 用户。工具默认 UID 和 GID 都为 1000，容器默认限用 1 个 CPU、512 MiB 内存和 128 个进程，`/tmp` 临时空间为 64 MiB。守卫用当前会话已核验的基线快照填充 `/workspace`。没有工作区的会话从空目录开始。若通过 `cwd` 指定子目录，快照中必须已经存在该目录。仅当会话与生效的主代理都允许时，`workspace_full` 才能写入临时副本。关闭连接会丢弃这些改动。服务不会挂载主机工作区或引擎套接字。

## 审批和验证

1. 在隔离会话中申请连接 `project-tools`，核对启动审批中的镜像 ID、快照、访问级别和网络目标。审批前不应向引擎发送请求。
2. 只为指定会话批准启动。确认连接进入 `ready` 状态，检查发现的工具，仅启用可信工具。其他符合条件的会话可以看到已批准目录中的工具名称，但需要各自申请启动。工具调用还须单独授权。
3. 关闭连接，确认状态为 `disconnected`。重新连接时会分配新的环境 ID。若无法确认容器归属，请先检查 `operation_result_unknown` 诊断并参阅[恢复指南](recovery.zh-CN.md)，再决定是否重试。不要仅凭容器名称删除容器。

## 按需启用网络

容器使用 `NetworkMode=none`。当镜像具备代理标签且显式设置了 `network_targets`，服务会设置 HTTP 代理环境变量，指向镜像内部的回环监听器。下方示例为该字段的值，使用时请替换为获准的确切目标。

~~~json
[
  {
    "host": "api.example.invalid",
    "port": 443,
    "allow_private": false
  }
]
~~~

支持代理的 HTTP 和 CONNECT 客户端可以访问该主机与端口。宿主会复核权限并连接已检查的地址。访问私网地址需为该目标单独授权，链路本地地址始终受限。

`settings.sandbox.network_limits` 默认允许 10 条并发连接，双向传输总量为 64 MiB，空闲超时为 30 秒。缺少必要的代理能力、引擎不可用或镜像不存在都会阻止启动。调整配置前请查看任务诊断。

## 工作区命令

在 Windows 主机上，隔离命令可以使用同一套经过核准的 Linux 镜像。先把所需程序装入镜像，保留 MCP 守卫标签并增加 `LABEL org.zeekagent.command.guard="1"`。每条命令使用新的非特权副本。标准模式可直接指定程序和参数，也可使用 `sh` 或 `bash`。极简模式只接受程序和参数，需指定 `target: "workspace"`。隔离会话不会退回到主机执行、本机验证进程或内置浏览器。

| 阶段 | 服务检查的内容 |
| --- | --- |
| 启动前 | 核对主智能体、有效写权限、工作区独占权、不可变镜像与输入清单。等待审批时文件变化会使原请求失效。 |
| 执行中 | 守卫只在租约有效时运行。每个网络目的地单独核对，并复查实际发放的授权编号。私网目标每次单独确认。 |
| 退出后 | 只有守卫可以返回文件快照。再次核对原始输入和权限后，最多写回 256 个有变更的文件，每个不超过 4 MiB。退出码非零时，即使文件已修改，命令仍为失败。 |
| 中断后 | 超时、取消和超过输出上限时不发布文件。结果未知或只完成部分写入的操作仍需核对。清理前验证数据库代次、会话、操作、镜像和环境标签。人工说明不能代替回收确认或成功退出凭据。 |

程序可以使用镜像内的 `/workspace` 及临时存储。仅涉及空目录的修改、不支持的文件类型无法写回。中断的修改核对完毕前，保留源目录和工作副本。

## 验证范围

本次已通过内存模拟引擎、合成工作区和本机回环客户端测试，并对守卫做了 Linux 目标的 Rust 元数据编译检查。尚未链接或运行 Linux 二进制文件，也未实测 Dockerfile 和真实容器引擎。使用真实数据前，请在目标引擎上以临时配置和合成数据验证完整流程。
