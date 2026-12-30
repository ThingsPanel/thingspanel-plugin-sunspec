# ThingsPanel SunSpec Modbus TCP 插件 2.0.0

通过真实 Modbus TCP FC03 读取 `SunS` 标识、Common 模型和后续模型链；应用比例因子并省略未实现值。接入点对应一个明确的主机、端口、Unit ID。SDK/runtime 负责平台认证授权、缓存发现列表、绑定及 MQTT 上报，驱动只实现 `Schema`、`Discover`、`Collect`。

**2.0.0 是需管理员明确迁移的主要版本。** 旧 1.0.0 的主机配置不能直接升级为可信设备。新版本使用管理员指定的私有端点、授权租户与随机接入引用，避免租户表单或回调访问任意网络地址。请先阅读 [安装与迁移指南](docs/INSTALL-MIGRATE-2.0.0.md)。

## 已实现的范围

| 模型 | 内容 |
| --- | --- |
| 1 | Common：厂家、型号、版本、序列号、地址；支持长度 65/66 |
| 101/102/103 | 单相、分相、三相逆变器，整数和比例因子 |
| 111/112/113 | 对应逆变器，IEEE 754 float32 |
| 201/202/203 | 单相、分相、三相电表，整数和比例因子 |
| 211/212/213 | 对应电表，IEEE 754 float32 |
| 802 | 通用 Battery Base（62 寄存器固定长度，监测） |

模型定义来自 SunSpec 官方仓库，固定到 `90b4a331dcca1d6eac69c1bead952fddcc5852e0`，原始文件存于 `models/` 并嵌入程序。运行期间不下载定义。按设备公布的 `ID,L` 前进，未知模型跳过且在发现描述中列出；只含 Common 或未知模型时明确报错。相同模型多次出现可分别输出。

这是只读实现，支持普通 Modbus TCP，不包含 RTU/串口、TLS/Secure SunSpec、设备控制、设备写入、IP/Unit ID 网段扫描，以及 700 系列、除固定 802 外的储能模型和带重复分组的模型。没有进行 SunSpec 认证或硬件互通验收。

## 802 Battery Base 标准监测

采用现有相同 SunSpec 官方模型仓 pin 中的未修改 model_802.json（62 个数据寄存器，不含 ID/L；SHA-256 e0e216bc2abf14214a1ade537ba5ae1a5addd2ff86d0b5d83275b35550152ead，Apache-2.0）。必须位于真实 SunS 链中，且声明长度精确为62；旧短版或其他不明长度不猜测。已有读取路径仍仅 FC03，绝无写操作、控制或电池命令。

- 输出容量 Ah/Wh、充/放电额定功率 W、自放电率 DisChaRte（%WHRtg/天，源模型单位标记 %WHRtg，源描述为每天）、SoC/SoCMin/SoCMax 百分比（%WHRtg），DoD/SoH 百分比、NCyc 循环计数、原始 ChaSt/LocRemCtl/Typ/State 枚举（LocRemCtl 仅反映状态，不是动作）、Hb 电池心跳计数（不据此推断在线）、Evt1/Evt2 标准位图、DC Bus 与 cell 电压 V、最大/最小 cell 电压所在 string/module 原始索引 CellVMaxStr/CellVMaxMod/CellVMinStr/CellVMinMod、实际及限制电流 A、实际总功率 W。保持官方点名、单位和原始正负号；不从 W/A 推断充/放电方向，不换算 AC/DC，不作控制。
- UINT32 NCyc 高寄存器在前，0xffffffff 省略，合法零计数保留；16位无效值、关联比例因子不合法时省略。SoC/最小/最大声明值超出 0..100 省略；DoD 可以超过100，不错误截断。没有添加 vendor-defined 点或推算值。
- 32项固定白名单仅标准监测；RW reserve/control、CtrlHb 控制器心跳、request、vendor events、warranty 日期、未列点一律不上报。读取模型跨度包含其寄存器但从不写入，也不向平台暴露可操作字段。
- 适用于开放相应 SunSpec 标准模型的自有设备，实际产品支持型号、固件、端口、寄存器基址及网络能力需由设备厂家和实例核实。普通 Modbus TCP 必须经过设备所有者授权。本版本已在合成 TCP 样本及 ThingsPanel 1.4.10 平台流程中验证，并非任何品牌专用集成或硬件认证。
- 参考 [SunSpec 802 model](https://github.com/sunspec/models/blob/90b4a331dcca1d6eac69c1bead952fddcc5852e0/json/model_802.json)、[SunSpec Device Information Model Specification](https://sunspec.org/wp-content/uploads/2025/01/SunSpec-Device-Information-Model-Specificiation-V1-2-1.pdf) §6.4.1/6.4.2、[Energy Storage Models](https://sunspec.org/wp-content/uploads/2025/01/SunSpec-Alliance-Specification-Energy-Storage-ModelsD4rev0.pdf)（Draft 4）。复用现有开放标准；未复制厂商非公开文档或第三方实现。

## 接入点配置

管理员通过安装器为唯一授权租户设置三个环境变量：`SUNSPEC_OWNER_TENANT_ID`（平台租户 ID）、`SUNSPEC_OWNER_REFERENCE_SECRET`（随机32字节的小写十六进制引用）、`SUNSPEC_OWNER_TARGET_JSON`（秘密配置，唯一设备端点）。以下仅为示例 JSON，地址须由管理员确认实际设备所有者、网络和端口；不使用文档示例作为生产目标。

```json
{
  "source_id": "solar-site-a-unit-1",
  "host": "192.168.1.2",
  "port": 502,
  "unit_id": 1,
  "base_address": 40000,
  "timeout_ms": 3000,
  "max_registers": 125
}
```

七项皆必填。仅允许单一 RFC1918 IPv4 / IPv6 ULA 字面地址，拒绝域名、公网、回环、链路本地、IPv4映射IPv6和任意 URL；测试专用回环入口不会在正常运行启用。不进行设备/网段扫描。管理员应以防火墙仅放行该设备目标及可信平台服务；普通 Modbus TCP 无传输层鉴权/加密，不宜跨不可信网络。

租户接入点表单只输入管理员提供的 `owner_reference` 和 `own_device_authorized=true`（确认授权）。不能输入主机、端口、Unit ID 或其他网络参数。旧版包含主机等字段的接入点不会自动继承信任，必须重新核对和配置。未配置三项、身份缺失或不匹配的运行实例不允许接入。

运行器仅用官方 SDK 1.1.0 Bearer 身份向平台 `/api/v1/plugin/service/access/list` 查询服务 sunspec；CE 1.4.9 源码 `internal/api/service_access.go`、`internal/api/plugin_runtime_identity.go` 校验 service 和 token 的实例身份；平台返回行必须严格匹配管理员租户、接入点 ID、服务插件 ID、唯一引用，绑定还需租户、接入点 ID、enabled/active、实际平台设备号（CE `serviceDeviceNumber`）、外部号以及平台凭证。平台服务创建流程下发的是 username-only token，原生 password 如存在则使用；不从回调取得凭证。每个轮次查询新鲜授权后才可连接指定端点，采集后以及每次 MQTT publish 前再查，异常、歧义、撤权及身份错误立即清除当前范围，停止上报；回调仅取消当前轮次并提示重新核对，不可添加/覆盖授权。SDK access-list 返回值不含本地 CONNECTOR_INSTANCE_ID 或授权租约；当前由受信任的安装器注入实例及托管 Bearer，服务端验证令牌所对应实例及服务，连接器不能从列表自行证明实例字符串相等，也无跨网络操作的原子租约。禁止把用户填写的 voucher 当成实例凭证。平台新鲜检查与网络操作之间仍存在不可避免的短时间窗口，撤权回调取消本轮 TCP；无回调时最长为当前15秒轮次且再次授权失败不得发布。

由于旧 discovery callback 不具备 caller tenant，回调仅可得到短期（15秒）匿名的通用单元发现缓存，且需要随机 owner reference；不返回真实厂商、型号、串号、地址或测量。复制正确引用不能启动设备读或绑定跨租户。首次真实设备发现由已授权的接入点轮次进行，无接入点则无设备访问。设备解绑后当前进程不再发现旧接入点（完整持续撤权请删除接入点、轮换引用并禁用实例；重新绑定需要新的接入点或明确启用）。此限制不等于认证发现接口的改造；合成样本已通过 stock 1.4.10 的租户隔离、绑定、流转及撤权验证。

- `unit_id`：1–255，不使用广播地址0。
- `base_address`：Modbus 报文零基地址；建议明确地址；-1 仅在该固定端点上探测40000、0、50000。
- `timeout_ms`：100–30000，操作超时仍受15秒整个轮次的上限。
- `max_registers`：1–125，超大模型自动拆分。

读寄存器仍完全使用 FC03；无写入、控制、跨设备自动探索。

## 设备 ID 和遥测

`Discover` 返回稳定 ID `unit-<unit_id>`，例如 `unit-1`；`Collect` 以同样 ID 为外层键。主机、序列号和实时值变化不会改变该 ID。跨接入点的唯一性由 runtime 的 `source_id` 隔离，避免序列号空白或重复导致冲突。同接入点更改 Unit ID 会更换设备身份；保持 Unit ID 替换硬件会保留逻辑身份。

字段名为 `m<模型ID>_<该模型出现序号>_<官方点名>`：

```json
{
  "unit-1": {
    "m1_1_SN": "FIXTURE-001",
    "m101_1_W": -234.5,
    "m101_1_WH": 123456780,
    "m101_2_W": 1000,
    "m111_1_W": 456.25,
    "m203_1_W": -1234,
    "m213_1_W": 789.5
  }
}
```

完整离线预期见 `testdata/expected-telemetry.json`；802 合成寄存器见 `testdata/battery802-registers.json`，独立选定数值预期见 `testdata/battery802-expected-subset.json`。点名与单位对应官方模型（如 W 为瓦、WH 为瓦时、Hz 为赫兹，PF 的 Pct 保留百分数单位）；不改换单位。比例计算为 `raw × 10^SF`，SF 必须在 -10…10 内。SF 本身不作为测量上报。

`int16/sunssf=0x8000`、`uint16/enum16=0xffff`、`bitfield32=0xffffffff`、`acc32=0`、空字符串和浮点 NaN/Inf 均省略。关联 SF 未实现或越界时，相关测量也省略；有效的普通零值和零事件位图保留。枚举、事件位图上报原数值，字符串按高字节优先解码并去掉 NUL 尾部。不会补零、伪造数据或把缺失值换成正常读数。原始数值最多为 32 位整数（含 802 NCyc）或 float32；遥测使用 float64 数值，比例换算可能产生浮点舍入，特别大的缩放后累加值不能保证整数精度。

读取多个请求不保证同一时刻的硬件快照。若设备重排相同模型的实例，出现序号所代表的测点也可能变化，需要重新核对平台属性映射。已知模型多出的尾部寄存器忽略，但按设备声明长度推进模型链。

## 不接硬件的完整复现

需要 Go（模块声明 1.22；本次实测 Go 1.26.2）。首次构建需访问 Go 模块源下载 `go.sum` 锁定的依赖，依赖缓存齐备后样本和测试可断网运行。

在本目录打开终端 A：

```sh
go mod download
go run ./cmd/simulator -listen 127.0.0.1:15020 -fixture testdata/sunspec-registers.json
```

另一个终端在同目录执行：

```sh
go run . -probe-config testdata/access-point.json
```

探测命令仅用于管理员显式本地 CLI 调试，不由平台回调或普通服务进程提供；直接运行生产驱动的 `Discover` 与 `Collect`，输出设备和遥测后退出，不要求平台/MQTT 凭证。样本服务是真实 MBAP/FC03 TCP 服务，驱动不读取样本 JSON，也没有 HTTP/通用 JSON 数据桥接接口。按 Ctrl+C 停止样本服务。

`testdata/sunspec-registers.json` 是明确标记的**人工合成离线寄存器样本**，不是现场抓包。476 个寄存器包含 Common、一个未知厂商模型、两份 101、111、203、213，覆盖负数、正负比例、32 位累加量、合法零及各种未实现值；整数以十进制保存，按高字在前编码到 Modbus 响应。`expected-telemetry.json` 为完整预期输出。

## 安装与平台运行

```sh
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -o sunspec-connector .
```

将二进制放到运行平台后，通过现有安装流程注入下列环境变量。runtime 通过 SDK 与平台对接，普通运行不传 `-probe-config`：

```sh
CONNECTOR_SERVICE_IDENTIFIER=sunspec \
CONNECTOR_INSTANCE_ID=sunspec-1 \
CONNECTOR_LISTEN_ADDR=:9001 \
THINGSPANEL_BACKEND_URL=http://backend:9999 \
TP_PLUGIN_RUNTIME_TOKEN_FILE=/run/secrets/plugin-runtime-token \
TP_MQTT_BROKER=tcp://mosquitto:1883 \
./sunspec-connector
```

`TP_PLUGIN_RUNTIME_TOKEN_FILE` 指向安装器提供的真实只读凭证文件，不能用样例字符串替代。可用 `TP_PLUGIN_RUNTIME_TOKEN` 替代文件。设备 MQTT token 由平台绑定流程提供。启动前管理员需通过安装器配置上述三个 SUNSPEC_OWNER_* 变量，不在公共清单写入真实值。

本目录保留 `Dockerfile`、`device-connector.yaml`、`plugin-catalog-entry.example.json`。镜像构建示例：

```sh
docker build --platform linux/arm64 -t your-registry/sunspec-connector:2.0.0 .
```

正式安装材料使用签名目录及真实架构摘要；清单中的 `registry.example.invalid` 和全零镜像摘要只作打包占位，禁止直接部署。通过官方安装器设置所需参数及托管身份。健康检查为 `/health`，默认 HTTP 端口 9001。镜像构建步骤从实际 Go 工具链及源码中整理 `/licenses`，包含首方 Apache2、SDK 官方授权原文、完整第三方许可/清单、SunSpec 模型原件及许可，以及实际 Go 工具链的许可和专利声明。

## 验证命令

```sh
GOMAXPROCS=1 go test -p 1 ./...
go vet ./...
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -o /dev/null .
```

测试在回环 TCP 上模拟上游，实际调用两个驱动入口，还经 SDK `ListDevices` 验证发现映射：覆盖全部 12 个测量模型、65/66 Common、三种标准基址、Unit 126、1/16/23 寄存器拆包、重复模型、负比例、未实现/越界 SF、NaN/Inf、未知模型、模型链缺失/越界/上限、报文长度/事务号/协议号/Unit/功能码/字节数错误、Modbus 异常、超时及取消。测试不访问外部设备。安全生命周期测试验证真实 SDK 鉴权请求、回调隔离、拒绝公网/域名、平台设备号与租户校验、撤权和错误时丢弃绑定等。

## 官方参考与依赖

- [SunSpec 官方规范入口](https://sunspec.org/specifications/)
- [SunSpec Device Information Model Specification 1.2.1](https://sunspec.org/wp-content/uploads/2025/01/SunSpec-Device-Information-Model-Specificiation-V1-2-1.pdf)：模型链、FC03、类型、比例和未实现值。
- [SunSpec 官方模型固定版本](https://github.com/sunspec/models/tree/90b4a331dcca1d6eac69c1bead952fddcc5852e0/json)：具体字段布局；原件、来源与摘要见 `models/`。
- [goburrow/modbus v0.1.0](https://github.com/goburrow/modbus/tree/v0.1.0)：成熟的 Modbus 编解码、事务/协议/Unit 校验、异常处理。通过 `NewClient2` 接入支持上下文取消及长度边界的本地 TCP transport，只调用 FC03。

| 依赖 | 固定版本 | 许可/说明 |
| --- | --- | --- |
| github.com/goburrow/modbus | v0.1.0 | BSD-3-Clause |
| github.com/goburrow/serial | v0.1.0 | BSD-3-Clause；Modbus 库的间接依赖，插件不启用串口 |
| SunSpec 官方模型定义 | commit 90b4a331… | Apache-2.0；`models/LICENSE`，未修改 JSON |
| github.com/thingspanel/device-connector-sdk-go | v1.1.0 | Apache-2.0；原模块包未包含 LICENSE；另行官方授权 b9d144eb 明确覆盖 v1.1.0 并随分发提供 |
| github.com/eclipse/paho.mqtt.golang | v1.5.0 | EPL-2.0 / EDL-1.0 双许可，沿用 runtime 依赖 |
| github.com/gorilla/websocket | v1.5.3 | BSD-2-Clause，间接依赖 |
| golang.org/x/net | v0.27.0 | BSD-3-Clause，间接依赖 |
| golang.org/x/sync | v0.7.0 | BSD-3-Clause，间接依赖 |

上表第三方许可副本存于 `licenses/` / `third_party/licenses/`；SDK 的历史模块未加文件，另行明确覆盖 v1.1.0 的官方许可证与范围声明随包提供。所有 Go 依赖固定在独立 `go.mod/go.sum`。本地 TCP 合成样本及 Linux 交叉编译验证通过，ThingsPanel 1.4.10（后端1.4.9）原生安装、所有者绑定、当前值、历史值、在线状态、租户隔离、解绑撤权和停用合成测试通过。真实设备型号、固件、现场链路及长时稳定性需按现场条件核实。

## Source and validation scope

This is an independent source repository. It includes implementation code and development test fixtures; it does not include platform acceptance records, device/tenant data, deployed services, release binaries or signed installation artifacts. The isolated stock ThingsPanel 1.4.10 synthetic acceptance is recorded in the migration guide. Physical hardware, production deployment and signed-package acceptance are distinct. See [source provenance](PROVENANCE.md).

## License

The ThingsPanel-owned code and build files explicitly listed in [LICENSE_SCOPE.json](LICENSE_SCOPE.json) use [Apache-2.0](LICENSE). Third-party libraries, schemas, models, generated bindings and their copyright/NOTICE files retain their original licenses; see [LICENSE_SCOPE.md](LICENSE_SCOPE.md) and third_party/. No third-party ownership is inferred from repository hosting.

The SDK repository's affirmative [Apache-2.0 scope grant](https://github.com/ThingsPanel/device-connector-sdk-go/blob/b9d144ebf337200717dd606f10512f69ebc5607b/LICENSE_SCOPE.md) expressly covers v1.1.0 source fa39f24ea7bdcbe781029ec515713e7804250134; exact LICENSE and LICENSE_SCOPE copies accompany distribution. The pinned v1.1.0 module archive did not contain a LICENSE file. This repository does not rewrite that tag/archive or claim the historic archive contained a file it did not contain. See the [official SDK repository](https://github.com/ThingsPanel/device-connector-sdk-go). Paid support or hosted services do not change the source license.
