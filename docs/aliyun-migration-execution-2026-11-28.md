# OA 迁移实施记录（2026-11-28）

## 最新验收：2026-11-29 00时，核心业务已切至阿里云

本节优先于下文历史进度。正式入口：https://zhongqinoa01.com 。正式服务器118.178.171.104，前后端镜像仍为生产基准2ea7d90，未夹带原工作区未发布的业务修改。

|工单|当前结论|
|---|---|
|01 环境|已通过；正式配置沿用原密钥，生产数据盘自动挂载，正式容器仅绑定回环端口|
|02 源清点|已完成；Zeabur独立服务器到期2026-12-20，平台12-31停止，不是12-1停的共享集群|
|03 版本|已完成；前后端2ea7d90，前端同域/api/v1|
|04 客户端|0.2.5已发布，新旧更新地址均返回0.2.5；Windows当前用户方式实际0.2.4安装及0.2.5覆盖升级成功；地址迁移、设置保留、安装产物及内置前端测试通过。尚未将客户端GUI登录/下载全过程作为已验收|
|05 数据备份|首轮和最终1240文件、25,015,629,052字节全量摘要通过；历史4文件19,518,812,291字节精确重建及摘要通过|
|06 演练|数据库完整性、70账号、13角色、182角色关联、211项目流程归属一致；60项业务测试、原管理员登录、5附件接口下载摘要通过|
|07 切换|已完成；旧端停止原业务进程，最终增量仅数据库3,051,520字节；阿里云唯一写入；域名A指向118.178.171.104；旧地址为HTTPS转发代理|
|08 保障|证书HTTP验证模拟续期通过并保存，certbot.timer启用；每日03:30北京时间生产备份及首轮恢复检查通过；整机重启恢复通过。告警接收人待提供，持续异地备份凭证/策略未配置，不能标记全部完成|
|09 观察退役|待连续48小时观察；旧库、旧附件、迁移OSS副本保留，不删除、不恢复旧库写入|

### 最终数据与入口证据

- 最终清单：OSS `migration-20261128/final/cutover-20261128/manifest.json`，SHA256 `5d18084503b3a77b17f69c343b4ae444c839ad8de8d018d41bc2ec8bd7dbbb6d`。
- 目标完整恢复标记：`/data/oa/migration-oss/final/cutover-20261128-verified.json`；日志`/tmp/oa-final-download.log`为`FINAL_RESTORE_VERIFIED 1240 25015629052`。
- 正式数据：`/data/oa/production`；正式编排：`/opt/oa/deployment/compose.production.json`；服务：`oa-production.service`，包含数据挂载依赖和启动健康等待。
- 历史TAR保留原字节、原结构；19.52GB历史文件复用业务内容后跨境仅新增43,247,888字节。源/目标状态为COMPLETE_REUSE / COMPLETE_VERIFIED_REUSE。
- 生效DNS由Zeabur管理的Cloudflare权威NS提供，已在该入口修改A记录；阿里云DNS控制台原记录尚不是权威。后续仍须安排权威DNS托管脱离Zeabur并核实域名注册商，不得把此次A记录切换误称为NS迁移完成。
- 公网新站首页/API均200；旧`zhongqinoa.zeabur.app/api/v1/health`为200。旧deployment确认仅运行`docker.io/library/nginx:1.28-alpine`，1个ready，不挂业务PVC，无原业务环境变量。
- 旧代理初次因CA链校验失败未就绪，已挂载源宿主机有效CA集合并设置验证深度3；保持TLS证书验证开启。修复日志：`/tmp/oa-bridge-repair.log`的`LEGACY_BRIDGE_ACTIVE_TLS_VERIFIED`。
- Nginx第一次reload后立即检查仍命中旧维护worker、返回503；后续新IP及正式域名首页/API复测200。工具已补充短重试，不把第一次检查失败掩盖为一次通过。

### 运行保障与重启证据

- `certbot reconfigure --webroot -w /var/www/letsencrypt --preferred-challenges http`模拟续期成功、配置保存；deploy hook重载Nginx，certbot.timer已启用。首次未覆盖旧DNS优先验证导致失败，已修正。
- 本地每日备份：`/usr/local/sbin/oa-production-backup.py`，`oa-production-backup.timer`北京时间03:30；目录`/data/oa/backups/production`。SQLite在线一致性副本、附件内容寻址增量、全量对象读回摘要、数据库恢复及5个附件恢复抽检。首轮23:56通过：1241文件、25,112,509,386字节（包括0.2.5发布文件）。不自动清理历史备份；持续异地备份尚未实现。
- 2026-11-28 23:59执行整机重启。启动标识由`03c0256c-ce49-49f0-8735-ec942e0d5f04`变为`44f158fd-4934-4998-96a3-6296063bdd45`。
- 重启后`/dev/vdb`自动挂载/data；oa-production、Docker、Nginx、certbot.timer及备份timer均active；生产前后端healthy；原管理员登录及权限检查再次通过。
- 临时SFTP账号oamigrate已设置过期，账号级访问已停用。来源43.131.228.57的安全组规则尚未清理。
- 专用RAM AccessKey停用已发起，但阿里云要求账户短信身份验证，尚未完成，不能记作已禁用。原范围及2026-11-30 11:00北京时间权限到期限制仍在。
- 故障告警渠道/接收人已询问用户，待答复；未冒称告警可以收到。OSS内已有本次迁移异地副本，不能等同于今后自动异地备份。

### 客户端与测试

- 0.2.5安装包SHA256：`7a8cc4da58e431eeeb9488f142fe42415df255ee25e3a1cac0e97664cf03256f`；新旧`/desktop-updates/win/stable/latest.yml`内容一致且版本0.2.5。
- 实际Windows安装测试目录：`C:/Users/94635/.codex/oa-private/oa-client-upgrade-test`。第一次安装返回1223；改用`/CURRENTUSER`后0.2.4安装及0.2.5覆盖升级均返回0，安装目录package.json确认为0.2.5。没有修改服务器账号密码。
- 本轮最终同步/历史复用7项测试、预复制3项测试、本地备份恢复与损坏拒绝2项测试通过。前述60项业务测试和3项客户端地址迁移测试结果继续适用。

开放新端写入后不得直接恢复旧数据库服务。若出现问题，先停新端写入、保全新增数据并核对，再制定回退操作。

## 最新状态：北京时间 22:48

- 首轮业务预复制完成：1240文件、25,015,629,052字节；源端COMPLETE，目标COMPLETE_VERIFIED，逐文件SHA256全部通过。该副本不代替最终停写同步。
- 历史归档仍在构建精确重建清单。OSS已有569个差异片段、43,247,888字节，最后写入22:48:06；完整TAR重建及最终摘要验收未完成。
- Zeabur域名详情页面已确认实际DNS记录：根域A为43.131.228.57，另有_acme-challenge TXT。权威NS为Cloudflare的cory/barbara；阿里云DNS控制台现有A记录尚不生效。最终可通过Zeabur现有管理入口修改生效A记录，不得只改阿里云非权威记录后宣称完成。
- ECS公网HTTPS维护入口已启用，源服务器通过curl --resolve验证118.178.171.104的TLS证书及迁移健康接口返回200。正式业务路由尚未开放。
- 浏览器控制读取多次超时；已通过DOM及截图重新读取源宿主机终端。未因此重复启动传输任务，未执行停写、DNS切换、正式容器启动或客户端发布。


以下为执行过程历史记录，最新状态以上方“最新验收”为准。

## 本轮实测

- 阿里云杭州 ECS `i-bp1gm1kkze73x32p2jpd`：运行中，4 核/8 GiB，公网 118.178.171.104，固定 5 Mbps，2027-10-29 到期。
- `/data` 为 `/dev/vdb`，196G 文件系统、剩余193G；系统盘剩余33G。正式目录仅4K，尚未迁入业务数据。
- Docker、Nginx、oa-preflight 服务 active。两个容器预检服务已运行约3周，端口仅绑定127.0.0.1:18082/18083。
- `/etc/oa/production.env` 权限600；证书有效期截至2027-02-04 02:44:11 UTC。未据此认定续期已自动化。
- Zeabur OA 位于腾讯云首尔独立服务器 43.131.228.57，2核/8GB，到期日2026-12-20。不是12月1日暂停的共享集群；平台仍提示12月1日起停止独立服务器续费、12月31日全面停止。
- 源服务器磁盘使用率73%，告警未启用；环境变量/配置和SSH凭证仍由Zeabur保存，有“需要处理”提示。
- 源主库 `/data/app.db` 约3MB，附件 `/data/asset-valuation/uploads` 约23GB，历史备份约19GB，客户端更新约611MB。
- 前后端部署记录均为PR #166；后端部署ID `6b079ecf9a6efec056d2ddc3`。GitHub对应main为 `2ea7d901ccae5073ff4cff9dfd4aa792964fa7ff`。
- 目标现有镜像为61131a4，落后于生产，不能用于正式接管。

## 已执行的变更

1. 源端通过SQLite backup接口生成 `/data/backups/migration-20261128T030550Z/app.db`，`PRAGMA integrity_check` 返回ok。
2. 同目录复制 `legacy-project-baseline.json`。此副本仍在源端，不是异地备份；附件与数据库尚未形成停写一致性快照。
3. 本地从2ea7d90创建隔离分支 `codex/aliyun-migration-20261128`，原工作区三项未提交归档页面修改未动。
4. 用户另行确认临时SFTP权限：仅43.131.228.57访问目标迁移目录，禁Shell和端口转发，48小时内到期，传输完成后禁用。
5. 已在源容器安装paramiko；在权限0700的备份目录内创建临时私钥，未输出私钥、未提交仓库。
6. 已在阿里云创建专用oamigrate账号、`/data/oa/migration-incoming/inbox`目录及`/etc/ssh/sshd_config.d/60-oa-migration.conf`。sshd配置检查及reload成功；有效配置输出确认ChrootDirectory、ForceCommand internal-sftp、DisableForwarding yes、AuthenticationMethods publickey。
7. 公钥保存在`/etc/ssh/authorized_keys/oamigrate`，权限已改为root所有0644（0600导致认证进程无法读取），限定来源43.131.228.57；expiry-time为20261130030000Z（北京时间11月30日11:00），早于授权48小时上限。端到端认证已通过；过期拒绝未实测。
8. 固定目标主机指纹的SFTP认证及小数据库传输成功。目标`/data/oa/migration-incoming/inbox/app-precopy.db`为3,051,520字节，SQLite完整性检查ok；源目标SHA256均为`ca47f20ea588cea7a35ad3fdde26ad370fccdf6133600dc4a91ac4d5eddbd5b9`。这只是初始数据库异地副本，不能代替最终停写备份。
9. 原工作树迁移工具测试：SQLite附件清单3项通过；客户端地址迁移3项通过。这些仅为本地单元测试，不替代生产恢复、客户端安装升级验收。

## 工单与完成门槛

|编号|工作|状态/验收|
|---|---|---|
|01|实时环境复核|磁盘、服务、证书、权限已实测；配置键值匹配、端口及备份策略待复核|
|02|源清点|服务器期限、数据路径、部署版本已确认；精确文件清单和配置归档待完成|
|03|版本对齐|目标2ea7d90前后端镜像已构建，基础检查通过；恢复后业务兼容验收待执行|
|04|客户端过渡|已有地址迁移模块，尚未集成打包；发布前验证旧安装配置保留、自定义地址不被改写、更新源可达|
|05|备份和预复制|源端数据库备份通过；加密传输、附件摘要、历史备份异地保留待完成|
|06|恢复演练|未开始；必须验证账号密码摘要、权限、旧项目基线、合同撤回、底稿并行审核、归档及附件|
|07|正式切换|未开始；只在演练通过后停写、最终同步、校验、切换HTTPS/DNS、开放唯一写入端|
|08|运行保障|未完成；验证证书续期、正式备份恢复、异地副本和可接收告警|
|09|观察退役|切换成功后观察48小时；不提前删除或退役源端|

## 回退

开放新端写入之前失败，可恢复旧端。开放写入后先停写并核对新增数据，禁止直接切回造成数据丢失。账号密码、权限、流程基线、既有密钥保留；智能客服API暂不阻塞迁移。

## 估时

预复制初测604秒传输58,781,496字节，约0.78Mbps；以此速率传输25,015,629,052字节约需71小时，超过当前临时密钥剩余有效期，原1–2工作日估算暂不能保证。必须优化并复测后更新排期，不静默延长权限。阿里云从GitHub下载33.1MiB源码约3秒，不能据此推定Zeabur链路速度。停机暂预留1–2小时，必须以演练和最终增量修订。

## 最新续行结果（替代下方早期阻塞状态）

- 用户已手动添加43.131.228.57/32的TCP22临时规则，连接及认证通过，无需重复添加。
- 源端`precopy.py`后台运行，扫描1240个文件，共25,015,629,052字节；包含数据库初始副本、流程基线、附件与客户端更新包，不包含19GB历史备份和密钥。
- 使用临时文件写入、源文件前后stat检测、SHA256清单、独占锁及失败重试。目标端独立全量摘要核验尚未执行，不能标记预复制完成。
- 固定生产提交`2ea7d901ccae5073ff4cff9dfd4aa792964fa7ff`源码包已下载到目标`/data/oa/build/2ea7d90/source.tar.gz`，解包至`/opt/oa/releases/2ea7d90`。后端镜像`oa-backend:2ea7d90`（短ID 568f20eac27e）、前端镜像`oa-frontend:2ea7d90`（短ID af2a638f7dd1）构建成功。前端以`VITE_API_BASE_URL=/api/v1`构建（20.06秒），dist中旧`https://zhongqinoa.zeabur.app/api/v1`精确字符串检索为0。未替换现有容器。
- 无网络、不挂载业务数据的临时容器检查：后端fastapi/sqlalchemy导入通过，前端nginx -t通过。仅为镜像基础检查，不替代业务恢复演练。
- 预复制日志最新核验为2,508秒、231,415,737字节，持续约0.74Mbps。仍未完成；19GB历史备份未迁出。
- 双连接限量测速各8MiB，分别161.4秒和699.22秒，总704.28秒。未证明并发提速，不切换为高并发。测试文件名`benchmark-0.bin`、`benchmark-1.bin`，不属于业务清单；后续应隔离清理，不能混入生产数据。
- 传输速率仍是实施阻塞项。当前钥匙截止北京时间11月30日11:00，不得静默续期；须在到期前评估进度并制定续传安排。尚未进行停写、最终数据库备份、DNS切换或正式生产启动。
- 浏览器读取日志超时后截图确认命令实际执行，后续不因超时盲目重启传输。

## 已知执行问题

### 续行核验：网络阻塞已定位

源端已后台执行固定主机指纹的连接测试，日志位于备份目录`connection-test.log`。返回socket.create_connection TimeoutError，未进入认证，未传输数据库。阿里云安全组`sg-bp17rscdy092exk6cq2t`的TCP22仅放行100.104.0.0/16（Workbench内网），没有43.131.228.57/32，因此须按用户已有临时通道授权新增单IP规则。点击添加规则后浏览器连续超时，未确认提交任何新增安全组规则。后续先核对是否存在，避免重复添加；不要改成0.0.0.0/0。传输结束时移除此临时规则。

网页终端反复断线，浏览器多次60秒超时；最后重建句柄读取源端也超时，阻塞小备份传输核验。typeText曾丢失路径斜杠，改用paste后路径复查成功。后续所有变更必须读取回执；超时不算执行成功，也不盲目重复。小文件认证和传输验证通过前不复制大数据、不停写。

恢复后优先核验：源端传输测试输出；目标账号/公钥/目录配置、实际SSH端口可达性；目标app-precopy.db及源备份摘要。若公钥已到期，不能静默延长此次48小时授权。传输完成后禁用专用公钥与账号，保留备份数据。


## 2026-11-28 晚间：OSS 加速已投入预复制

用户已确认本次 OSS 费用上限150元，以及新增 oa-migration-20261128 专用RAM账号。杭州 Bucket 为 zhongqinoa，传输加速已开启。官方跨境上传费1.25元/GiB；约44GB单次加速费约55元，另有存储、请求及重传费用。

权限策略 OAMigration20261128 已绑定成功，限定 migration-20261128/ 对象读写、分片及前缀列举，有效条件截至2026-11-30T03:00:00Z（北京时间11:00）。无控制台访问，无其他云资源权限；完成后禁用凭证。两端凭证 /tmp/oa-oss-creds.json 为0600；本机回环地址临时交付服务已停止，凭证不得进入仓库或报告。

接口实测：前缀内PUT/GET=200且内容一致；前缀外GET=403 AccessDenied。源端16MiB加速上传5.3秒，25.33Mbps，HTTP200。持续传输19/1240文件、1,502,390,014字节、443秒，约27Mbps。第17个文件约1.44GB，计数停留时正在上传大文件。

ECS内网下载已启动，首批16文件59,219,897字节约2秒，逐文件SHA256校验通过。源端日志 /tmp/oa-oss-upload.log；目标日志 /tmp/oa-oss-download.log。源端SDK隔离在 /tmp/oa-oss-lib；目标虚拟环境 /data/oa/migration-oss/venv。

SQLite预复制副本使用backup生成并通过integrity_check。文件下载至 /data/oa/migration-oss/precopy，不覆盖 /data/oa/production。脚本 deploy/aliyun/oss_transfer.py 交付SHA256为12b4081990ccc8a8a7e6035a11b2ba1efa8efc61b845e6bdf89de4e307618555。使用分片断点续传、全文件SHA256校验及80GiB尝试上传量保护；预算及脚本保护不是阿里云计费硬限额。

原SFTP预复制尚未终止；两个暂存目录不能混用。约19GB历史备份尚未启动OSS保全。生产配置合并、恢复演练、客户端过渡、停写及最终增量、正式切换、运行保障仍未完成。按持续样本剩余业务纯上传约2小时，不等于整体完成时间，切换停机窗口待演练修订。


### 隔离恢复基础验收（同日晚间）

生产配置来源核验通过：uvicorn_pid_7_environment_and_cwd，21项设置，源配置文件权限0600。未打印密钥。演练环境配置扩展为24个键。

隔离容器 oa-rehearsal-backend-1 / oa-rehearsal-frontend-1 使用2ea7d90镜像，分别仅监听127.0.0.1:18095和18094，均healthy。后端根路径status=ok，前端HTTP200。

演练库 /data/oa/rehearsal/data/app.db 与下载的源端一致性副本比对：users全部70行完全一致（含密码散列、状态等字段）；roles13行完全一致；user_roles182行完全一致；projects的211个ID与workflow_version全部一致。流程统计LEGACY164、PARALLEL_WORKPAPER_V1为47。SQLite integrity_check=ok。使用production_entry.py阻止初始管理员重置；业务附件只读挂载。此验收不等于登录及完整流程验收，不等于附件已传完。

进度回报已提交两端后台任务，将筛选后的非敏感计数日志写入迁移前缀progress/source.json和progress/target.json，每30秒更新。须验证报告时间新鲜度；不能只凭旧进度判断后台健康。

### 2026-11-28 21时续行验收（覆盖早期未开始状态）

- 21:16进度：业务521/1240文件、9,861,422,098字节已上传并由ECS完成摘要校验。预复制未完成，不可切换。
- 历史备份源目录已清点为 /data/backups/workpaper-release-20261029，约19GB。oss_history.py 已交付两端，SHA256为2dd4323cf852ef325b18525331fb19797cdaa0900e31f869451a774faa44ee17。上传任务等业务precopy-complete后开始；下载任务等历史完整清单后开始。目标 /data/oa/history-backups/workpaper-release-20261029，与正式业务分离。两端进度状态分别为WAITING_FOR_BUSINESS_PRECOPY和WAITING_FOR_HISTORY_UPLOAD，不能标记已迁完。
- 目标镜像六组业务测试60 passed，17.60秒。覆盖完整流程、操作类底稿、归档、流程基线、合同审核、密码校验。4项warning包括只读测试目录无法写pytest缓存及依赖弃用提示。日志 /data/oa/rehearsal/pytest-acceptance.log；测试容器无网络、无生产数据挂载。
- 演练库使用原有管理员配置真实登录成功；auth/me=200且ADMIN角色存在；projects=200；未登录projects=401。未更改密码。
- 5个现有附件经实际下载接口返回200且响应SHA256与磁盘一致。文件ID 4、6、13、17、18。仅为抽查，不替代最终全量校验。
- 目标 /data 当次检查剩余184GB，系统盘剩余32GB；Docker与Nginx开机启动已启用。
- /etc/oa/production.env.candidate 已从通过演练的源配置生成，0600，沿用原密钥。数据库、附件、更新包与基线路径均为容器/data下对应路径，PUBLIC_API_BASE_URL为新域名。compose.production.candidate.json 两镜像更新为2ea7d90，编排语法通过；尚未替换正式文件或启动正式容器。
- 证书续期实测发现旧auth hook依赖 /run/oa-acme-ready 人工确认，不能自动续期。dry-run停在验证钩子约8分钟后已终止；certbot.timer仍disabled。正式DNS切换后需改为webroot自动HTTP验证并dry-run通过，再启用timer与Nginx重载hook。不得把现有有效证书等同于自动续期通过。
- DNS当次查询仍指向43.131.228.57，未切换。

### 客户端0.2.5迁移版（准备完毕，未发布）

源端stable清单确认最新0.2.4。基于其已验证runtime复制生成0.2.5，前端文件逐一摘要比对无变化。只迁移旧默认后端地址至新域名，保留自定义后端、账号列表、下载目录等偏好；更新源更改为新域名的 /desktop-updates/win/stable/。

已通过：3项地址迁移单元测试；实际config.js加载/保存/重启测试；新装默认值和更新源检查；内置前端HTTP冒烟测试；安装包MZ、SHA512、文件长度与latest.yml一致性校验。尚未执行真实Windows升级安装与正式线上更新检查，不能标记客户端全部验收。

安装包99,827,508字节，SHA256：7a8cc4da58e431eeeb9488f142fe42415df255ee25e3a1cac0e97664cf03256f。安装包、blockmap、release.json、latest.yml已交付 /data/oa/releases/desktop-0.2.5 并逐一SHA256通过。未复制到更新服务目录，未更改旧客户端stable清单。必须在新站准备就绪后发布；旧更新入口需要保留供未升级客户端获取迁移版本。

仍待完成：业务全量预复制与完整清单校验、历史备份完整保全、最终停写方案及增量、正式HTTPS/DNS/客户端切换、证书自动续期、备份及异地副本、告警、整机重启恢复、48小时观察。旧端仍继续提供业务写入。

### 最终停写及旧地址过渡工具准备

已通过Zeabur Server终端进入源宿主机ubuntu账号，sudo可用；运行方式为k3s。OA deployment为service-69e06fdf345a78e2a2f77517，单副本，数据卷为local-path PVC，挂载容器/data。实际namespace、pod、PV与宿主机路径已保存在源端 /opt/oa-migration/context.json，不凭猜测拼接路径。宿主机只读访问数据库确认211项目。独立venv与oss2安装成功，原有临时凭证范围及期限不变。

最终同步工具oss_final.py已交付源端 /opt/oa-migration/oss_final.py 和目标 /data/oa/migration-oss/oss_final.py，SHA256为96c26eb3fdf832d2810524040eaceebb7b5bd286b37edf5f97bc1c2da59b0ac4。运行前检查目标deployment副本数为0且匹配Pod全部退出；源仍运行时实测PASS_RUNNING_SOURCE_BLOCKED。工具不自行停写、启服或切DNS。最终数据库使用SQLite backup，未变附件复用OSS现有对象，目标恢复到独立final目录，最终校验全文件摘要及账号、角色关联、项目流程归属。相关本地测试通过。

源端原部署已备份到 /opt/oa-migration/original-deployment.json，0600，不进入Git。旧地址过渡配置与patch已生成但未应用：替换旧业务进程为Nginx代理，转发到阿里云118.178.171.104，TLS使用zhongqinoa01.com并验证证书链，保留WebSocket及上传能力。官方nginx:1.28-alpine已预拉取，nginx -t通过。必须在最终数据验证、新站就绪后才应用；不得在新端开放写入后直接恢复旧数据库服务。

### 历史备份提速：精确TAR重建

清点历史目录实际4文件：TAR 19,516,334,080字节、SQLite 2,478,080字节、SHA256清单119字节、日志121字节。为减少重复跨境上传，新增oss_history_reuse.py，SHA256为45e8d0ad125797e6b15a95abb1e4e716055f03ca1d4e46b358db6eb209db65a7。依据大小及SHA256复用业务预复制中完全一致的文件载荷，其余TAR头、填充和差异数据压缩传输；阿里云重建原始字节流并验证每段和整个文件SHA256。保留原TAR文件，不重新打包或改变归档格式。

原oss_history.py上传/下载等待进程各1个已精确终止。新上传任务运行在宿主机 /opt/oa-migration/oss_history_reuse.py，日志 /opt/oa-migration/history-reuse.log；新下载任务位于 /data/oa/migration-oss/oss_history_reuse.py，日志同目录history-reuse.log。新格式history/complete.json为exact-tar-reuse-v1，不能再用旧直接下载脚本读取。两端仍使用同一历史备份独立目录，未触碰正式业务目录。

本地测试覆盖长文件名、PAX时间戳、符号链接元数据、末尾填充的逐字节一致性，同大小不同内容不复用，损坏片段不能生成已验证归档。10项迁移工具测试全部通过；生产历史备份的实际复用量及完整校验仍待任务完成后记录。
