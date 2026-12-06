# 体检时间登记系统

这是一个用于内部局域网的体检日期与时间段登记系统。服务器部署在 Windows 7 x64 管理员计算机上，多台旧 Windows 客户端只需浏览器即可使用。系统不依赖互联网、云服务、Node.js、前端构建工具或独立数据库服务。

> 业务规则：普通用户一旦确认登记，不能修改、删除、撤销或更换日期和时间段。异常记录只能由管理员填写原因后受控作废；作废保留历史，原时间段永久取消，不会重新放号。

## 1. 核心功能

- 浏览开放日期、任意长度/间隔的时间段并登记；
- 数据库事务保证一个时间段最多一人成功；
- request token 保证双击、刷新重提和网络重试幂等；
- 姓名模糊、人员编号精确、指定日期及日期范围查询；
- 管理日期、容量、开放窗口、时间段和集中状态机；
- append/replace 复制日期时间段，创建和应用时间段模板；
- 管理登记、受控作废、分页筛选和操作日志；
- 生成中文、可筛选、适合横向打印的 Excel；
- SQLite Backup API 备份、完整性检查、保留策略和安全恢复；
- 管理员密码哈希、session 超时、CSRF、内网来源限制和输入校验；
- Windows 7 离线安装、防火墙、开机启动、每日备份、健康检查和客户端快捷方式脚本。

## 2. 架构与选型

应用采用 Flask application factory 和两个 Blueprint：普通端 `app/blueprints/public.py`、管理端 `app/blueprints/admin.py`。Jinja2 服务端渲染页面，核心流程使用普通 HTML 表单，JavaScript 关闭时仍可使用。

业务不变量集中在 `app/services/`，路由不直接实现抢号或状态规则。数据库通过 Python 标准库 `sqlite3` 使用显式 SQL migration，不使用 ORM。Waitress 提供 Windows 生产 WSGI 服务。

选择此组合是因为目标设备只有约 2 GB 可用内存，且可能完全离线。SQLite 位于服务器本地磁盘；客户端永远不直接访问数据库文件。系统不使用 Django、FastAPI、PostgreSQL、Redis、Nginx、Docker、React、Vue 或 WebSocket。

## 3. 生产环境与兼容边界

- Windows 7 旗舰版 SP1 Build 7601，x64；
- HP 280 Pro G3 MT，4 GB 内存；
- Python 3.8.10 x64；
- Flask 2.3.3、Waitress 2.1.2、openpyxl 3.1.5；
- 服务器静态地址 `192.168.100.101`；
- 允许网段 `192.168.100.0/24`；
- TCP 端口 `8080`；
- 安装目录 `C:\MedicalBooking`；
- 目标分辨率 1024x768、1366x768。

代码不使用 Python 3.9+ 专属类型语法、`match` 或其他高版本语法。页面不使用 CSS Grid、自定义 CSS 变量、ES module、`fetch()`、CDN、在线字体或浏览器本地存储作为业务状态。

生产服务器必须校准系统日期、时间和时区。日期是否过期、登记开放窗口、确认时间和备份时间均以服务器本地时钟为准。

## 4. 项目结构

```text
app/                    Flask 应用、Blueprint、服务、模板和静态文件
config/                 配置示例；真实 config.ini 不提交
migrations/             显式 SQL migration
scripts/                Windows 安装、运行、备份、恢复和运维脚本
tests/                  单元、集成、并发、路由、导出和备份测试
data/                   本地 SQLite 数据库目录
exports/                Excel 导出目录
backups/                SQLite 备份目录
logs/                   运行日志目录
log/                    项目实施与验收记录
requirements-lock.txt   完整生产依赖锁定
requirements-dev-lock.txt 开发测试依赖锁定
run.py                  Waitress/Flask 应用入口
```

`data`、`exports`、`backups`、`logs` 中的运行数据被 `.gitignore` 排除。不得把真实数据库、配置、密钥、日志、备份或导出文件提交到源码仓库。SQLite 数据库不能放在网络共享目录。

## 5. 数据库与一致性保证

`migrations/001_initial.sql` 创建：

- `schema_migration`：已应用版本；
- `admin_user`：管理员及 Werkzeug 密码哈希；
- `schedule_day`：日期、容量、状态、开放窗口和公告；
- `time_slot`：任意时间段、排序和状态；
- `booking`：不可变登记、幂等 token、确认号和作废信息；
- `slot_template`、`slot_template_item`：时间段模板；
- `operation_log`：业务审计日志。

每次连接设置 `foreign_keys=ON`、WAL 和 5000 ms busy timeout。每个请求使用独立连接并在请求结束关闭。

抢号由 `app/services/booking_service.py` 使用 `BEGIN IMMEDIATE` 完成：先检查唯一 request token，再从数据库读取日期和 slot 状态，验证开放窗口及过期规则，插入 booking，以 `status='AVAILABLE'` 为条件更新 slot，写审计日志并提交。`UNIQUE(slot_id)`、`UNIQUE(request_token)` 和受条件保护的 UPDATE 共同防止重复登记。确认号碰撞最多重试 5 次。

## 6. 开发环境

开发机可使用 Python 3.8.10：

```bat
py -3.8 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev-lock.txt
copy config\config.example.ini config\config.ini
```

编辑 `config\config.ini`，将 `[paths]` 改为开发机的绝对路径，并设置至少 32 个字符的随机 `secret_key`。创建对应目录后：

```bat
set MEDICAL_BOOKING_CONFIG=%CD%\config\config.ini
.venv\Scripts\python.exe -m flask --app run.py init-db
.venv\Scripts\python.exe -m flask --app run.py create-admin admin
.venv\Scripts\python.exe run.py
```

开发服务器也应使用 Waitress 入口；不要在生产环境使用 Flask debug server。

## 7. 自动化测试

```bat
.venv\Scripts\python.exe -m compileall app tests
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing --cov-fail-under=85
```

并发测试使用真实临时 SQLite 文件、多个线程和独立连接，覆盖 20 个 token 抢同一 slot、同一 token 并发重试、不同 slot 并发成功和竞争后的完整性检查。测试也覆盖 migration、容量、重叠、状态机、CSRF、模板事务、作废、Excel 样式、WAL 备份、恢复和关键路由。

## 8. 准备离线 wheel

在一台联网且可运行 Python 3.8 x64 的兼容 Windows 机器上执行：

```bat
py -3.8 -m pip download --only-binary=:all: -r requirements-lock.txt -d wheels
py -3.8 -m pip download --only-binary=:all: -r requirements-dev-lock.txt -d wheels-dev
py -3.8 -m pip install --no-index --find-links=wheels -r requirements-lock.txt --target wheel-check
```

检查命令必须没有联网下载或源码编译。生产依赖全部锁定；不要在服务器运行无版本限制的 `pip install -U`。

离线部署包建议结构：

```text
deployment/
├── python-3.8.10-amd64.exe
├── wheels/
├── application.zip
├── install.bat
└── README.md
```

`application.zip` 包含本仓库源码，但不包含 `.git`、`.venv`、测试数据库或真实配置。将 `wheels` 解压到最终 `C:\MedicalBooking\wheels`。

## 9. Windows 7 生产部署

1. 以管理员身份安装 `python-3.8.10-amd64.exe`，选择 64 位并记录安装路径。
2. 把完整应用解压到 `C:\MedicalBooking`，确认存在 `C:\MedicalBooking\app\__init__.py` 和 `wheels`。
3. 以管理员身份打开命令提示符：

   ```bat
   cd /d C:\MedicalBooking
   set PYTHON_EXE=C:\Python38\python.exe
   scripts\install.bat
   ```

4. 安装脚本验证 Python 3.8.10 x64，创建 `runtime` 虚拟环境，以 `--no-index --find-links=wheels` 安装依赖，生成随机 secret，初始化 migration。
5. 创建首个管理员：

   ```bat
   scripts\create_admin.bat admin
   ```

6. 交互输入至少 10 个字符的独立密码。不要把密码写入脚本或文档。
7. 配置防火墙与任务计划：

   ```bat
   scripts\configure_firewall.bat
   scripts\create_scheduled_tasks.bat
   ```

8. 首次前台启动，观察错误：

   ```bat
   scripts\start_server.bat
   ```

9. 在另一窗口运行 `scripts\health_check.bat`。成功后服务器访问 `http://127.0.0.1:8080`，客户端访问 `http://192.168.100.101:8080`。
10. 重启服务器并验证 `MedicalBookingServer` 随系统启动。

若 Python 安装程序在 Windows 7 无法运行，先确认系统为 SP1 x64，并补齐操作系统所需签名与运行库更新；不得改用未锁定的 Python 版本绕过检查。

## 10. 配置说明

真实配置为 `C:\MedicalBooking\config\config.ini`：

| 字段 | 含义 | 生产示例 |
|---|---|---|
| `server.host` | Waitress 监听地址 | `0.0.0.0` |
| `server.port` | 监听端口，1–65535 | `8080` |
| `server.threads` | Waitress 线程数 | `4` |
| `application.secret_key` | session 签名随机密钥，至少 32 字符 | 安装脚本生成 |
| `application.language` | 页面语言标识 | `zh_CN` |
| `application.session_timeout_minutes` | 管理端空闲超时 | `30` |
| `paths.database` | 本地 SQLite 文件 | `C:\MedicalBooking\data\booking.db` |
| `paths.exports` | Excel 目录 | `C:\MedicalBooking\exports` |
| `paths.backups` | 备份目录 | `C:\MedicalBooking\backups` |
| `paths.logs` | 轮转日志目录 | `C:\MedicalBooking\logs` |
| `backup.retention_days` | 自动清理严格命名旧备份的天数 | `14` |
| `network.allowed_subnet` | 应用允许的客户端网段 | `192.168.100.0/24` |
| `search.access_mode` | `open` 或 `code` | `open` |
| `search.access_code` | code 模式的查询口令 | open 模式留空 |
| `logging.level` | 日志级别 | `INFO` |
| `logging.max_bytes` | 单日志最大字节数 | `5242880` |
| `logging.backup_count` | 轮转文件数量 | `5` |

修改监听地址、端口或路径后，先停止任务、备份配置和数据库、修改配置、同步防火墙/健康检查设置，再启动验证。当前 Windows 脚本按固定端口 8080 编写；变更端口时必须同步修改 `start_server.bat`、`configure_firewall.bat` 和 `health_check.py`。

配置缺失、secret 太短、code 模式无口令、字段非法、目录不存在或不可写时，应用拒绝启动，不会静默回退到开放设置。

## 11. 防火墙与网络

`scripts\configure_firewall.bat` 必须以管理员运行。脚本先删除同名规则再建立规则，因此可重复执行，不会积累重复项：

```text
规则名：MedicalBooking TCP 8080
方向：入站
协议/端口：TCP 8080
远程地址：192.168.100.0/24
```

用 `ipconfig /all` 确认服务器保持静态地址 `192.168.100.101` 且没有地址冲突。应用不信任 `X-Forwarded-For` 等代理头，日志记录实际连接 IP。

## 12. 任务计划

`scripts\create_scheduled_tasks.bat` 创建：

- `MedicalBookingServer`：系统启动时以 SYSTEM/最高权限运行 Waitress；
- `MedicalBookingDailyBackup`：每天 02:00 调用备份 CLI。

在“任务计划程序”中逐项打开任务，设置“如果任务失败，每隔 1 分钟重新启动，最多 3 次”，并确认“如果任务已在运行，则不启动新实例”。Windows 7 的 `schtasks` 创建命令不能完整设置失败重试，因此这一步必须人工完成。

验证：

```bat
schtasks /Query /TN "MedicalBookingServer" /V /FO LIST
schtasks /Run /TN "MedicalBookingDailyBackup"
scripts\health_check.bat
```

检查任务“上次运行结果”为 `0x0`，并检查 `backups` 新文件及 `logs` 日志。启动脚本退出码会传递给任务计划程序。

## 13. 客户端快捷方式

在每台客户端运行 `scripts\create_client_shortcut.bat`，脚本在当前用户桌面创建指向 `http://192.168.100.101:8080` 的 `.url`。客户端不安装 Python、数据库或专用程序。

## 14. 管理员日常操作

1. 登录 `/admin/login`；
2. 创建日期，设置正整数容量、可选开放/关闭时间和公告；
3. 新增任意 `HH:MM` 时间段，或从其他日期复制/应用模板；
4. 检查无重叠、未超容量后将日期从 DRAFT 改为 OPEN；
5. 使用登记管理按姓名、编号、部门、日期、状态、时间段或操作员筛选；
6. 在详情页查看完整信息和审计历史；
7. 异常时填写 2–500 字原因后受控作废；
8. 定期导出 Excel、检查备份和操作日志；
9. 完成后将日期改为 FINISHED，临时停止登记使用 CLOSED。

FINISHED 和 CANCELLED 是终态，不能重新开放。取消整个日期会取消尚未登记的 AVAILABLE 时间段，但保留 BOOKED 及 CONFIRMED 历史。

## 15. 时间段、复制与模板规则

- 允许任意合法长度和间隔，首尾相接不算重叠；
- AVAILABLE 和 BOOKED 是有效时间段，总数不能超过容量；
- BOOKED 不能编辑、停用、取消或删除；
- DISABLED 恢复时重新检查重叠和容量；
- append 在现有时间段后追加；
- replace 先删除目标日期未登记时间段；只要目标日期存在任何 CONFIRMED 或 VOIDED 历史就拒绝；
- 复制和模板应用在一个事务中执行，任一项失败则全部回滚；
- 生成的是独立记录，来源后续变化不影响目标。

## 16. Excel 导出与打印

管理端可按指定日期、日期范围、部门、姓名、人员编号筛选，并选择是否包含 VOIDED。导出保存到 `exports` 后安全发送，不允许路径遍历。

工作簿包含固定中文列、粗体表头、冻结首行、自动筛选、细边框、合理列宽、备注换行、横向打印、单页宽度、重复表头、页边距和导出时间页脚。零结果仍生成带表头和说明的合法工作簿。使用 Excel/WPS 打开后选择打印预览，确认纸张尺寸与本地打印机设置。

## 17. 手动和自动备份

手动备份可在管理首页点击“立即备份”，或服务器本机执行：

```bat
scripts\backup_database.bat
```

备份使用 SQLite Backup API，支持 WAL 活跃状态；完成后执行 `PRAGMA integrity_check`，只有 `ok` 才成功。文件名为 `booking_YYYYMMDD_HHMMSS.db`，默认保留 14 天。清理只处理备份目录中符合严格命名规则的文件。

建议每周把最新已验证备份复制到加密 U 盘并存放在不同地点。不要在服务运行时手工复制单个 `booking.db` 代替备份。

## 18. 数据库恢复

恢复只能在服务器本机由有权限人员执行：

1. 通知用户停止登记；
2. 在任务计划程序中结束并禁用 `MedicalBookingServer`；
3. 确认 8080 不再监听；
4. 执行：

   ```bat
   cd /d C:\MedicalBooking
   scripts\restore_database.bat C:\MedicalBooking\backups\booking_20260720_020000.db
   ```

5. 阅读确认提示。流程先检查来源完整性，再为当前数据库创建紧急备份，通过临时数据库和原子替换恢复，执行 migration 和恢复后完整性检查；
6. 重新启用并运行服务器任务；
7. 执行 health check、管理员登录和一条查询验证。

若恢复后业务数据不正确，立即停止服务，使用恢复前输出的紧急备份重复上述流程。损坏备份会在替换当前数据库前被拒绝。

## 19. 升级与回滚

1. 停止并禁用服务器任务；
2. 运行手动备份并确认 integrity check；
3. 复制整个当前程序目录（不含可重建虚拟环境也可，但必须保留配置）；
4. 保留 `config\config.ini`、`data`、`backups`、`exports`、`logs`；
5. 替换应用代码、migration、锁定依赖和脚本；
6. 离线执行 `runtime\Scripts\python.exe -m pip install --no-index --find-links=wheels -r requirements-lock.txt`；
7. 设置 `MEDICAL_BOOKING_CONFIG`，执行 `python -m flask --app run.py init-db`；
8. 执行 compileall、测试、integrity check 和 health check；
9. 启动任务并完成普通登记、后台日期/时间段和 Excel smoke test；
10. 若失败，停止服务，恢复旧程序目录和升级前数据库备份。

## 20. 日志

- `logs\medical_booking.log`：应用日志，默认 5 MB、保留 5 个轮转文件；
- `logs\startup.log`：Waitress 启动/退出及退出码；
- 管理端“操作日志”：登录成功/失败、日期/slot/模板变更、登记、并发冲突、作废、导出、备份、恢复和密码变更。

浏览器只显示中文通用错误；完整 traceback 仅写服务器日志。日志不记录密码、session cookie、CSRF token、完整 request token 或 secret key。

## 21. 常见故障排查

### 页面无法访问

运行 `scripts\health_check.bat`。若本机失败，检查任务、`startup.log`、配置和端口；若本机成功而客户端失败，检查 IP、网线、网段和防火墙。

### 防火墙或网段

运行 `netsh advfirewall firewall show rule name="MedicalBooking TCP 8080"`，确认 remoteip。客户端必须属于 `192.168.100.0/24`。

### IP 冲突

断开服务器网线后从其他机器 ping `192.168.100.101`；仍有响应表示可能冲突。由网络管理员修正静态地址分配。

### 端口占用

执行 `netstat -ano | findstr :8080`，根据 PID 查找进程。不要同时启动第二个 Waitress 实例。

### database is locked

系统等待 5 秒后显示“系统繁忙”。检查是否有杀毒软件、同步软件或人工工具长期打开数据库；确保数据库在本地磁盘。不要删除 WAL/SHM 文件。持续发生时停止服务后备份并检查完整性。

### 配置无效

直接运行 `scripts\start_server.bat` 查看中文启动错误。检查 secret 长度、目录存在和可写、端口范围、网段格式、查询模式和口令。

### 管理员忘记密码或停用

在服务器本机执行：

```bat
scripts\create_admin.bat reset admin
scripts\create_admin.bat disable admin
scripts\create_admin.bat enable admin
```

该批处理同样支持 `create` 子命令；为兼容首次部署，`create_admin.bat admin` 等价于 `create_admin.bat create admin`。

### Excel 无法生成

确认 `exports` 可写且磁盘未满，检查应用日志；不要把 exports 配置到网络共享。

### 备份失败

检查 `backups` 权限、空间、文件名冲突和数据库完整性。批处理返回非零退出码，任务计划会记录失败。

### 未随开机启动

查询 `MedicalBookingServer` 的上次运行结果，检查 SYSTEM 对安装目录的权限及 `startup.log`。手工运行任务进行复现。

## 22. 完整性与健康检查

```bat
set MEDICAL_BOOKING_CONFIG=C:\MedicalBooking\config\config.ini
runtime\Scripts\python.exe -m flask --app run.py integrity-check
scripts\health_check.bat
```

完整性命令必须输出 `ok`。`GET /health` 只检查应用和轻量数据库查询，正常返回 200；它不泄漏路径、配置、版本或用户数据。

## 23. 安全边界

系统部署在受控内网，使用 HTTP，不提供 HTTPS、LDAP、OAuth、2FA、云备份或互联网暴露能力。session cookie 使用 HttpOnly 和 SameSite=Lax；内网 HTTP 下不能强制 Secure，启用 Secure 会导致客户端无法登录。

即使在内网，系统仍强制密码哈希、30 分钟空闲超时、POST 状态变更、全表单 CSRF、开放重定向防护、服务端输入校验、Jinja 自动转义、不可预测确认号、本地数据库隔离和来源网段检查。不要把 8080 映射到公网。

普通查询默认不显示完整电话、管理员细节或内部备注。需要更严格限制时将 `search.access_mode` 改为 `code` 并设置口令，重启服务。

## 24. 未采用技术及原因

- 不使用独立数据库/Redis/Celery：增加离线安装、内存和维护成本；
- 不使用 Nginx/Caddy/Docker：Windows 7 内网单机不需要额外层；
- 不使用 SPA/Node.js/AJAX：旧浏览器兼容和无 JavaScript 可用性优先；
- 不使用 WebSocket/微服务：业务量小且事务一致性更适合单体；
- 不使用客户端共享 SQLite：会破坏安全、锁与数据完整性；
- 不使用级联删除：历史登记和审计记录必须保留。

## 25. 上线前验收清单

- [ ] Windows 7 SP1 x64、Python 3.8.10 x64 已确认；
- [ ] 静态 IP、系统时钟、时区和网段正确；
- [ ] 离线依赖安装无联网和源码编译；
- [ ] 配置 secret 已随机生成且真实配置未进入源码包；
- [ ] migration、integrity check、compileall、pytest、coverage 全部通过；
- [ ] 首个管理员已创建且默认/样例密码不存在；
- [ ] 防火墙只允许 `192.168.100.0/24` 访问 8080；
- [ ] 开机任务、每日备份、失败重试和退出码已验证；
- [ ] 20 线程同抢一个 slot 恰好一人成功；
- [ ] 普通登记、重复提交幂等、成功页刷新已验证；
- [ ] 日期、容量、重叠、模板、复制与状态机已验证；
- [ ] 普通端不存在修改/删除/撤销接口；
- [ ] 管理作废保留数据并取消原 slot；
- [ ] 查询隐私和 code 模式已验证；
- [ ] Excel 内容、打印预览和零结果已验证；
- [ ] WAL 活跃备份、保留策略、损坏备份拒绝和恢复演练已完成；
- [ ] 1024x768、1366x768 及目标旧浏览器实机检查完成；
- [ ] U 盘异地备份责任人与周期已确定。

## 26. 卸载或迁移

1. 停止并删除两个任务：

   ```bat
   schtasks /End /TN "MedicalBookingServer"
   schtasks /Delete /TN "MedicalBookingServer" /F
   schtasks /Delete /TN "MedicalBookingDailyBackup" /F
   ```

2. 创建最终备份并复制数据库、备份、配置、日志及所需导出到安全介质；
3. 删除防火墙规则：`netsh advfirewall firewall delete rule name="MedicalBooking TCP 8080"`；
4. 迁移时在新服务器按完整部署流程安装，不直接运行旧虚拟环境；
5. 使用安全恢复流程导入备份，运行 migration、integrity check、health check 和业务 smoke test；
6. 客户端地址变化时重新生成快捷方式；
7. 确认迁移成功和备份可恢复后，按单位数据销毁制度处理旧目录和介质。

## 27. Windows 7 实机验证说明

macOS/Linux 开发环境只能验证 Python、SQLite、页面、并发、Excel 和备份逻辑，不能证明 `.bat`、`netsh`、`schtasks` 或目标旧浏览器已在 Windows 7 实机通过。上线前必须按第 25 节完成实机验收并记录操作者、时间和结果。
