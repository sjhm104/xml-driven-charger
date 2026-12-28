# 充电机模拟器：开发代理约定

## 1. 项目定位

- 工作区：`E:\充电机\模拟工具`
- 目标：没有真实充电机时，用电脑 USB-RS485 模拟充电机，与 DTU 联调。
- 技术栈：Python 3.14.7 + PySide6 6.12.0 + `PySide6.QtSerialPort`。
- 支持协议：EB90 通用充电机规约、Modbus-RTU（上海 2024 版）。
- 一个串口、一台从站设备；不做多设备、多地址、Modbus TCP。
- 用户使用中文交流；修改后必须实际跑测试，不要只做静态说明。

## 2. 常用命令

```bat
:: 源码运行
.venv\Scripts\python.exe -m app.main

:: 自测
.venv\Scripts\python.exe selftest.py

:: 打包
build_exe.bat
```

打包输出：`dist\ChargerSim\ChargerSim.exe`。

## 3. 硬性约束（用户明确要求）

- **绝对不要修改用户的装置类型表 XML**，只改工具程序。
- **不要自动安装 SDK/工具/改环境**；环境安装只给教程，由用户自己执行。
- **启动时不自动加载上一次 XML**，必须手动点“加载 XML...”。
- “加载 XML...”要记住上次选择 XML 的文件夹（`xml_dir`）。
- **未加载 XML 时不能打开串口**，点击要提示并拒绝。
- 串口是 **电脑 USB-RS485 的 COM 口**，必须手动打开。
- EB90 地址固定为 1，不显示地址选择；Modbus 模式地址默认 `0x15`，允许在顶部修改，写 `0x5001` 也会修改。
- 报文监视只保留 `RX / TX`，RX 红色、TX 蓝色；去掉 ERR/ECHO。
- 报文监视与运行日志导出支持 TXT / Markdown / Word（`.docx`），不要 CSV；三种格式正文均为与 TXT 相同的逐行文本，**不要用表格样式**。Word 用纯标准库 `app/docx_export.py` 的 `write_lines_docx()` 生成，不引入第三方依赖；Word 正文保留颜色：报文的 RX 红色 `#D70015`、TX 蓝色 `#0062CC`，运行日志的“错误”红色 `#D70015`、“警告”橙色 `#B25000`。
- 运行日志提示词：只有 `WARN` → `警告`、`ERR` → `错误` 用中文前缀；`INFO`/`MODEL`/`SKIP`/`SIM` 等普通日志前不加提示词。
- 去掉高级工具栏、故障注入、模板编辑、录制响应等入口。
- 去掉 XML 检查按钮和弹窗；XML 告警只显示在左侧标签/运行日志。
- 不要 `data/templates.json`，不要依赖实物抓包；默认值来自协议规格书。
- 只写定值 `DataReference="W"` **不支持**：加载 XML 时忽略并记录提示；不要显示在点表/参数页。
- 遥信表只读；遥信模拟复选框直接表示实际状态：**勾选=合，不勾选=分**。模型/系统写成合时复选框自动勾选；用户手动点击后按用户值写点并记入 `_yx_manual`（模型轮询不覆盖手动值），切换 XML/协议或重置时清空；`_clear_yx_overrides()` 清除手动值交回模型，“全部置分”把所有遥信置分并清手动值。
- 遥控是命令，不是开关状态；遥控表显示最后结果/最后时间，不显示分/合。
- 电池模型默认运行，不要启动/停止/重置/活化按钮。
- 电池模型只在 DTU 轮询查询对应组时才写点表；后台 tick 不直接改点值。
- 左侧分类固定为 **遥测 / 遥信 / 遥控 / 定值**，不要在 UI 里另起一套分类。
- 不要显示“读写/Access”列或提示；读写权限只在内部执行。
- 合位必须红色加粗显示。
- Modbus 参数按钮要和 EB90 一样可用（打开参数表）；不要删除。

## 4. 当前架构

| 文件 | 作用 |
|---|---|
| `app/main.py` | 入口（调用 `apply_macos_theme`） |
| `app/ui_style.py` | macOS 浅色主题：Fusion + QSS、配色常量、运行时绘制勾选/箭头/分类图标 |
| `app/main_window.py` | 主窗口：串口、协议分流、XML/点表交互协调、界面布局 |
| `app/log_panel.py` | `LogPanel`：报文监视/运行日志标签页、过滤、自动滚动、导出入口 |
| `app/exporters.py` | 报文/运行日志 TXT/Markdown/Word 导出纯逻辑（无 Qt 依赖） |
| `app/docx_export.py` | 纯标准库逐行 Word(.docx) 生成（支持逐行颜色） |
| `app/param_dialog.py` | `ParamTableDialog`：参数对话框公共基类（搜索/标签页/名称-系数-配置值表/校验） |
| `app/point_view.py` | 数值显示解码、说明文本、点数据区字节读写纯逻辑（无 Qt 依赖） |
| `app/table_helpers.py` | 点表列宽/表头适配与表格项构造辅助 |
| `app/battery_profile.py` | 电池默认值、定值驱动模型、模型与点表同步/清空领域逻辑（无 Qt 依赖） |
| `app/yx_sim.py` | `YxSimController`：遥信手动指定/置分纯逻辑状态管理（无 Qt 依赖） |
| `app/device_model.py` | EB90 XML 点表模型、访问属性、跳过只写定值 |
| `app/protocol_engine.py` | EB90 应答引擎（0x01/0x02/0x1A/0x1B/0x83/0x03） |
| `app/protocol_defaults.py` | 按型号的协议出厂默认值 |
| `app/battery_model.py` | SOC/电压/告警模型、快照写点 |
| `app/battery_config_dialog.py` | EB90 电池/点值参数对话框 |
| `data/battery_config.json` | 按 `profiles[xml_stem].point_values` 分节保存，型号间隔离；有型号加载时不套用旧版无型号配置 |
| `app/modbus_codec.py` | Modbus-RTU 帧与 CRC16 |
| `app/modbus_model.py` | Modbus 寄存器模型、上海 XML 解析、状态快照映射 |
| `app/modbus_engine.py` | Modbus 01/03/05/06/0F/10 应答、异常、地址变更 |
| `app/modbus_config_dialog.py` | Modbus 参数表对话框 |
| `app/xml_validator.py` | EB90 XML 点表校验（仅日志/左侧告警） |
| `app/point_format*.py` | 点格式 sidecar |
| `app/preset_store.py` | 预设 |
| `app/paths.py` | 源码/打包资源路径 |

### 数据流

- EB90：`QSerialPort` 字节 → `FrameCodec.extract()` → `MainWindow._handle_frame()` → `ProtocolEngine` → `_send_response()`。
- Modbus：`QSerialPort` 字节 → `ModbusCodec.extract()` → `_handle_modbus_frame()` → `ModbusEngine` → `_send_response()`。
- 界面/领域边界：纯领域与导出模块（`device_model`、`modbus_model`、`battery_model`、`battery_profile`、`point_view`、`yx_sim`、`exporters`、`docx_export`）不依赖 PySide6；Qt 组件集中在 `main_window`、`log_panel`、参数对话框、`table_helpers`、`ui_style`。
- 分帧重同步：Modbus 未知功能码或 CRC 错只丢 1 字节，不死等 8 字节；编解码器层仍保留不完整帧。残帧空闲超时（`RX_IDLE_TIMEOUT_MS=60ms`，由 `_rx_timeout_timer` 和 `_check_rx_timeout` 清理）与缓冲上限在 `MainWindow` 层处理，避免伪长头卡队。
- 每个 EB90 组的 `bytearray` 是唯一数据源；XML 点只是类型化视图。
- Modbus 使用独立的 `ModbusModel`，寄存器按 **地址** 存储；不要把 EB90 的 `GroupNo/EntryNo/FUN/INF` 语义套到 Modbus XML。

## 5. EB90 约定

- 帧：`EB 90 | 长度 | 地址 | 功能码 | 子类型 | 数据区 | 8 位累加和`。
- 功能码：
  - `0x01` 查询 → `0x81`
  - `0x02` 控制 → `0x82`，结果 1 字节（`0x01` 成功 / `0x81` 失败）
  - `0x1A` 写定值 → `0x1A`，按 `FUN` 偏移只写 `point.can_write` 的定值点（不越权写 R 点或 W 空洞），回显与请求等长的组内实际数据区（R 字节回真实值）
  - `0x1B` 读定值 → `0x1B`，只返回可读点，按 XML 实际点表长度，不额外补字段
  - `0x1A/0x0C` 恢复出厂 → 1 字节结果
- `DataReference`：
  - `R/RO/READ` 只读，参与 `0x1B` 读
  - `RW`/空/未知 读写
  - `W` 只写定值已取消支持；`DeviceModel.load_xml()` 直接跳过，记录到 `skipped_write_only`
- `0x1B01` 当前 WTJND XML 只有 3 个定值点时返回 6 字节；不要人为补“电池剩余容量”字段。XML 真有第 4 行时才按 8 字节返回。
- `protocol_defaults.py` 的型号默认值来自规格书，不来自实物抓包。
- 点格式系数统一存 `PointFormat.scale`（表格第 6 列与“点格式...”对话框都写 `_formats` 并持久化到 `point_formats.json`，不改 XML 解析出的 `point.factor`）；`encode_eng` 换算超字段范围时抛 `ValueError`，由调用方提示并保持原数据，**不再回退按原值写入**。
- 电池模型角色匹配：遥信按 `SIGNAL_ROLE_NAMES` 去空格完整名称精确匹配（`远程活化状态` / `自动活化状态` 不映射为模型 `activation`）；含“告警值 / 阈值”的 YC 不映射为实测角色（如 `操作电压告警值`）。不做跨型号内部物理联动（XML 无法表达各型号内部影响关系）。

## 6. Modbus-RTU（上海版）

- 串口：9600、8N1、无校验。
- 默认从站地址 `0x15`；广播地址兼容 `0x00` / `0xF0`，广播写执行但不回复。
- 支持功能码：`01`、`03`、`05`、`06`，兼容 `0F`、`10`。
- 写 `0x5001` 改变从站地址，应答使用新地址。
- 寄存器区及分类：
  - `0x0001–0x0020` 状态线圈 → 遥信
  - `0x2001–0x200B` 运行参数 → 遥测
  - `0x4001–0x400A` 历史记录 → 遥测
  - `0x5001–0x5009` 配置参数 → 定值
  - `0x6001–0x6007` 命令线圈 → 遥控
- XML：`D30I-CQ1000WT24P48P220MD.xml`（上海版）。
- 解析规则：
  - `MeasureDefine.GroupNo` → 保持寄存器地址；`Factor` 为系数
  - `SignalDefine.GroupNo + EntryNo` → 线圈地址
  - `ControlDefine.IEDDot` → 命令线圈地址
  - `FixValDefine/SetPointDefine.IEDDot` → 配置寄存器地址
- 默认配置：地址 `0x15`、容量 12Ah、活化截止 23.00V、容量衰减报警 0%、内阻告警 100.00mΩ、自动活化 180 天、均充 30 天、切换 20 天。
- 配置寄存器 `0x5001–0x5009` 系数取自代码内 `CONFIG_FACTORS`（规格/转发表口径：`0x5003` 0.01 V、`0x5005` 0.01 mΩ，其余 1），**不使用 XML `Transcoe`**（XML 里恒为 1，真正系数在转发表处理）。`0x5003` 工程值即伏特值直接驱动模型 `cutoff`。
- `状态格式` 下拉框只在 Modbus 的“遥信”分类显示（FC01 字格式协议行为本身未改）。
- FC01 状态格式支持两种，UI 必须用容易理解的描述：
  - `16位字（每16位合成一个字，高字节在前）`（默认，匹配上海版规格书示例）
  - `标准线圈位（按位打包，低位在前）`
- Modbus 模式电池 profile 为 24V：浮充 27.0V、均充 28.5V、放空 21.0V、欠压 22.5V、截止 23.0V。
- 遥测在 FC03 查询时由电池模型写入保持寄存器（`area="holding"`）；模型只接管 4 个状态线圈 `0x0003/0x000D/0x0011/0x0012`（`MODEL_STATUS_COILS`），在 FC01 查询时写入（`area="coil"`）。遥测/定值表格手动改值后 `manual=True`，模型刷新跳过；遥信被用户在遥信模拟手动点击后同样置 `manual=True`（对应 `reg.value` 合/分），并同时记入 `_yx_manual`。
- 配置写入 `0x5002/0x5003/0x5004` 同步电池容量/截止/报警容量；命令 `0x6001/0x6002/0x6003` 同步活化启动/停止。
- `reset_defaults()` 和 `apply_modbus_snapshot()` 都不再把线圈 `0x0001` 默认置 1（避免默认出现“合”）；非模型接管的状态线圈不被模型覆盖。

## 7. 界面约定

- 整体为 macOS 浅色卡片风格（`app/ui_style.py`：浅灰底 `#F5F5F7`、白色圆角卡片、主色 `#007AFF`、合位 `#D70015` 红色加粗）。
- 勾选框由 `MacVectorStyle` 矢量绘制（QSS 里不要加 `QCheckBox::indicator` 规则，否则会覆盖矢量绘制）；下拉/微调箭头用 64×64 超采样 PNG 缩放显示，兼顾高分屏清晰度。应用/打包图标由 `ensure_app_icon()` 生成多尺寸 ICO。
- 顶部第二行：协议选择（显示名“通用充电机协议 / Modbus RTU”，内部数据仍为 `eb90`/`modbus`）、Modbus 地址、XML 文件名、加载 XML、自动应答。
- 左侧：遥测/遥信/遥控/定值 四类（Modbus 也使用同一界面，不另起分类）；XML 摘要、告警、遥信模拟、电池模型。左侧**不要外层 QScrollArea 滚动条**，卡片从顶部紧贴排列、末尾加 stretch；遥信模拟列表高度固定缩小（约 180px 内），不要显示“勾选为合…”说明文字（仅保留勾选框 tooltip）。
- 遥信模拟每行：复选框勾选状态=当前合/分，右侧徽标只显示 `合` / `分`（合红色加粗、分深色），不要改回“强制合/自动合”分类；按钮用普通白底深字按钮“全部置分”（不要用浅色 link 文字），不提供“已强制 N 项”标签。`_clear_yx_overrides()` 不能清空 `_modbus_yx_points` 映射。
- 数据类型列表选中项用浅灰圆角底 `#E7E7ED` + 深色粗体字（不要蓝底，否则彩色图标看不清）。
- 顶部表单标签用 `_field_label()` 固定宽度，剩余空间放最右 `addStretch(1)`，避免“协议:”等标签被拉伸导致文字与下拉框间距过大。
- 辅助文字统一深色 `#3A3A3C`、字号不小于 9pt（TX 蓝色 `#0062CC`、RX 红色 `#D70015`），避免字色过淡看不清。
- 表格 `QTableWidget::item` **不要设 padding**（否则 Qt 会把行内编辑器按 padding 内缩导致右移/下移）；行内编辑器样式统一写在 `QTableWidget QLineEdit`（`min-height: 0` 等），保证编辑器与 `visualRect` 像素级重合。遥控（YK）表列宽用 `_fit_yk_columns()`（按表头/单元格字体计算，只放大不缩小，`最后结果` 下限 120px），不能复用 6 列遥信的“字节/位”窄宽度。
- 所有下拉框统一使用 `app.ui_style.MacComboBox`（不能换回普通 `QComboBox`：QSS 生效后普通 QComboBox 的菜单式弹窗会覆盖输入框；`MacComboBox.showPopup()` 会把弹窗移到输入框正下方，空间不足时翻到上方）。
- 报文监视工具栏只保留 HEX 文本框过滤 + 自动滚动/导出/清空，不要恢复“全部 / RX / TX”下拉过滤。
- 电池模型卡片只保留“参数...”入口；已移除“交流供电、A/B/C 相失电”复选框和 SOC/电压/状态标签，不要恢复。
- EB90 表格手动改遥测（列 4/5/7）记入 `_yc_manual` 保持覆盖，模型轮询写入后由 `_apply_yc_overrides` 重放，说明列标 `手动覆盖`；切换 XML/协议、菜单“重置数据”或保存电池参数对话框后清空交回模型。只读遥信规则不变；不加“清除手动覆盖”按钮。
- 切换 XML、重载 XML 或切换协议时必须清空遥信覆盖/基础值并 `battery_model.reset()`，防止旧表状态残留到新表。
- 右侧：EB90 风格表格；Modbus 的遥测/定值同样使用 9 列 `组/名称/偏移/长度/原始值(HEX)/原始值/系数/工程值/说明`，遥信/遥控按各自列显示。
- Modbus 表格不显示“读写”列；EB90 的 `Access=` 说明也已移除。
- 搜索、点格式（仅 EB90）、XML 告警。
- 底部：报文监视（纯 HEX）+ 运行日志；右侧底部面板高度限制在 **190~270px**（默认比例约 440:270，`setMinimumHeight(190)` + `setMaximumHeight(270)`，大窗口下也不要撑出大片空白），`frame_view`/`event_view` 用 stretch=1 铺满标签页。
- 报文监视用 `QTextCursor` 着色追加时，**只在已有内容时才在行前 `insertBlock()`**，最后一行后不能留空段落块，否则自动滚动到底会在下方露出一块空白。
- 电池参数：EB90 打开 `BatteryConfigDialog`；Modbus 打开 `ModbusConfigDialog`（30 项遥测/定值，可手动覆盖）。两个对话框都分 **遥测 / 定值** 两个标签页，表格三列为 **名称 / 系数 / 配置值**（配置值按工程值填写，原始值 = 配置值 ÷ 系数）。
- 系数语义：通用充电机协议（EB90）遥测系数取 XML `Factor`（采集时处理），定值系数取 XML `Transcoe`（转发时处理）；Modbus 遥测/定值系数均在转发时处理（遥测取 XML `Factor`，定值取代码内 `CONFIG_FACTORS` 规格/转发表系数），不使用 Modbus XML 的 `Transcoe`。
- 不要恢复已删除的 `modbus_panel.py` 独立面板；当前界面已统一到 EB90 风格。

## 8. 打包与仓库

- `build_exe.bat` 必须保持 **GBK（cp936）+ CRLF**，不要把中文脚本存成 UTF-8/LF；`.gitattributes` 已约定 `*.bat text eol=crlf`。
- 打包脚本不再复制 `templates.json`；`data` 目录由程序启动时自动创建。
- `build_exe.bat` **只检查不自动安装/升级 PyInstaller**（未安装则提示安装命令并退出，遵守“不自动改环境”）；打包参数与 `--icon`（`ensure_app_icon()` 生成到 `%TEMP%`）统一在 `build_exe.bat` 维护，生成 spec 用 `--specpath` 写到 `%TEMP%\chargersim_spec`（因 `.gitignore` 有 `*.spec`，不依赖/覆盖仓库根目录的本地 spec）；清理目录只删 `build` 和 `dist\ChargerSim`，**保留 `dist` 根目录下用户的 zip 发布包**；目录删除检查用 `if exist` 判断结果，不用易受 `findstr` 影响的 `errorlevel`。
- 修改后至少运行：

```bat
.venv\Scripts\python.exe selftest.py
```

- 现有测试覆盖 EB90、DataReference、只写定值忽略、Modbus 上海版、CRC/异常、电池映射，以及重同步/超时、点值型号隔离、0x1A 点级权限、手动覆盖、角色精确匹配、规格系数与 UI 回归。
- `selftest.py` 不依赖本机绝对路径：存在本机参考 XML 时用真实表测试，不存在时自动生成同结构内置合成 XML 到系统临时目录（退出自动清理），可在任意电脑直接运行；`FIX_XML_PATH` 不存在则 SKIP。
- Git 仓库：`https://github.com/sjhm104/xml-driven-charger.git`，默认 `main`。
- 未经用户要求，不要自行 commit/push，也不要代传 GitHub Release 附件。
- GitHub 443 不稳定；需要时可用 `git -c http.curloptResolve=github.com:443:140.82.114.3 ...`。

## 9. 快速排查

- 定值一直 `--`：没收到 `0x1B` 读请求。
- 遥信勾选状态与实际值：二者始终同步（模型写合会自动勾选）。用户手动取消勾选后该点记入 `_yx_manual` 保持分、不被模型轮询改回；想交回模型控制调 `_clear_yx_overrides()`，想全部置分用“全部置分”按钮。
- Modbus 全部 `SKIP 地址不匹配`：检查顶部 Modbus 地址（默认 `0x15`）与 DTU 主站请求地址是否一致。
- Modbus 状态字序不一致：切换“状态格式”中的 `16位字` / `标准线圈位`。
- 串口无报文：确认 COM 口是 USB-RS485、A/B、GND、手动打开串口、XML 已加载。
