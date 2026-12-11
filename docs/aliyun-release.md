# 阿里云正式站发布

在 GitHub Actions 中从 main 手动运行 **Release OA to Aliyun**。填写现网前后端镜像共用的标签。首次从已上线的签发补传版切换时为 `signoff-0104b36ce3d1`。后续取最近一次成功发布的 `gh-<40位提交SHA>`。镜像与运行中容器不一致时，流程会在切换前停止。

## 一次性接通访问

阿里云 RAM 管理员建立 OIDC 身份提供商，发行方为 `https://token.actions.githubusercontent.com`，受众为 `sts.aliyuncs.com`。给 GitHub 创建发布角色，信任策略的主体指定该提供商，操作为 `sts:AssumeRoleWithOIDC`。将信任条件 `oidc:iss`、`oidc:aud` 和 `oidc:sub` 用 StringEquals 分别限定到上述发行方、受众和 `repo:ZLZ1995/OA:ref:refs/heads/main`。此流程的部署作业使用分支身份。限制 main 的写入权限。

管理员将 deploy/aliyun/cloud-command.sh 登记为杭州云助手 Shell 命令，关闭命令参数，超时 3000 秒。角色需有该命令及杭州目标 ECS 的 `ecs:InvokeCommand` 及查询运行结果的 `ecs:DescribeInvocationResults` 权限。按阿里云 RAM 操作的资源级支持范围授权，云助手须已在实例上运行。此角色可在该实例执行系统命令，请将执行权限仅授予目标实例。在仓库 Settings → Secrets and variables → Actions → Variables 填入以下仓库变量。无需长期 AccessKey，也无需对 GitHub 开放 SSH。

| 变量 | 取值 |
| --- | --- |
| ALIYUN_OIDC_PROVIDER_ARN | RAM 提供商的完整 ARN |
| ALIYUN_ROLE_ARN | 上述发布角色的完整 ARN |
| ALIYUN_COMMAND_ID | 预设命令的 ID |
| ALIYUN_ECS_ID | 杭州正式实例 ID |

## 发布和核验

工作流在 Linux 环境运行后端、前端测试和严格构建，前端使用同域 /api/v1。GitHub 预发布包只含当前公开仓库的应用代码、迁移文件、静态资源及发布脚本。预发布标签关联该次构建的准确提交。包创建成功后，GitHub 取得短期角色凭证，由云助手将包下载至实例并核对 SHA-256。

实例检查数据盘、Compose 配置与两个容器的镜像 ID，构建候选镜像，调用既有生产备份及恢复核验脚本，再启用候选版本。变更仅涉及 Compose 的两个镜像字段，原环境文件、数据目录、端口及 Nginx 配置继续使用。应用启动执行本版数据库升级。实例检查健康接口、修订接口和前端文件，随后 GitHub 检查正式域名的提交标识、健康状态和未登录的修订接口（应为 HTTP 401）。

切换期间本机应用检查失败时，脚本尝试恢复保存的旧 Compose 镜像配置，保留数据库及备份。若正式域名复核或回退失败，先用 Actions 记录中的 InvokeId 核对云助手执行结果和实际版本，核查新增业务数据再决定后续处理。首次出具和修订版可共享工单号，出现新版写入后须验证旧程序对多轮数据的兼容性。禁止直接覆盖现库。

本流程继承现网镜像的 Python 依赖与 Nginx 运行环境。依赖清单发生变化会在切换前停止，需要在 GitHub 提交配套基础镜像变更。
