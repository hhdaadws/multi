# AGENTS.md
中文回答
本文件为 Codex（Codex.ai/code）在本仓库中工作时提供协作指引。

## 常用命令

### 安装依赖
```bash
pip install -r requirements.txt
```

### 运行程序
```bash
python multi_emulator_pyqt.py
```

### 运行测试
```bash
python simple_test.py                   # 模块导入冒烟测试
python simple_color_detection_test.py   # 颜色识别验证
```
当前未使用正式测试框架（pytest / unittest）。

### 构建可执行文件
```bash
pyinstaller multi_emulator_pyqt.spec
```
构建输出目录为 `dist/multi_emulator_pyqt/`。

### 其他入口
```bash
python start_external_scan_service.py   # 云端扫码任务循环
python shouquan.py                      # 授权 API 工具
```

## 架构概览

这是一个用于《阴阳师》的 Python 自动化系统，用于在多个安卓模拟器实例之间管理寄养与放卡任务。

### 1. 图形界面层
- **`multi_emulator_pyqt.py`**：PyQt5 图形界面，负责多模拟器管理、任务编辑、日志展示和设备配置，是主入口。

### 2. 任务管理
- **`module/base/task.py`**：`task` 类，包含调度字段（`target_time`、`card_time`）、过期时间、跳过时段等。
- **`module/tasks/task_manager.py`**：任务生命周期管理。
- **`module/base/cloud_api_client.py`**：`CloudAPIClient` 单例，负责 REST API（获取/更新任务、扫码任务）。
- 系统支持两种执行模式：**本地模式**（读取 `C:/data/config/data.json`）和 **云端模式**（通过 REST API + 管理码认证）。

### 3. 调度器
- **`module/scheduler/multi_device_scheduler.py`**：通过 `ThreadPoolExecutor` 在多个模拟器实例之间协调任务执行。
- **`module/scheduler/task_allocator.py`**：使用负载均衡策略分配任务。

### 4. 任务执行分发
- **`module/base/method/processor.py`**：`execute(task, skip_json_write, force_task_type)` 是核心分发入口：
  - 寄养任务 -> `jiyang.run(task)` -> 返回 `(result_code, screenshot)`
  - 放卡任务 -> `jiyang.run_fangka_task(task)` -> 返回 `result_code`
  - 通过 `ErrorCodeManager` 将结果码映射为延迟时间，并更新 `task.target_time`
  - 云端模式通过 `skip_json_write=True` 和 `force_task_type` 跳过本地时间判断

### 5. 游戏自动化（`module/jiyang/`）
- **`jiyang.py`**：核心自动化引擎。`run(task)` 负责寄养，`run_fangka_task(task)` 负责放卡。内部处理登录、ADB 交互、模板匹配、OCR、基于优先级的目标选择等。
- **`jiyang_config.py`**：`USE_STATE_MACHINE` 标志用于控制使用传统流程还是状态机流程；`get_run_function()` 返回实际运行入口。
- **`jiyang_optimized.py`**：优化版寄养逻辑，包含多线程扫描能力。
- **状态机相关：**`fangka_state_machine.py`（放卡）、`saoma_state_machine.py`（扫码）、`lunchbox_state_machine.py`（饭盒）。主寄养状态机由 `state_machine.py` / `jiyang_states.py` / `jiyang_state_run.py` 组成，工厂为 `jiyang_state_machine_factory.py`。相关文档有 `state_machine_flow.md`、`状态机迁移说明.md`。
- **`asserts.py`**：所有 `Button` 模板定义，模板图片位于 `C:/data/jiyang/`。
- **`bottom_detector.py`**：列表滚动位置检测（顶部/底部）。
- **`external_scan_handler.py`**：云端扫码服务处理器 `ExternalScanHandler`。
- **`device_state_manager.py`**：多设备执行时的线程安全设备状态隔离。
- **`parallel_recognizer.py`**：并行模板识别器 `OptimizedJiyangScanner`。

### 6. 设备接口层
- **`module/base/method/adb.py`**：ADB 操作封装，如 `screenshot()`、`tap()`、`swipe_down()`、`start_yys()`、`close_yys()`。通过 `set_current_adb_device()` / `get_current_adb_device()` 维护线程本地设备上下文。
- **`module/screenshot/nemu_ipc.py`**：通过 MuMu Player 12 的 `external_renderer_ipc.dll` 走 IPC 高性能截图，绕过 ADB。
- **`module/adb/multi_device_adb.py`**：多设备 ADB 协调层。
- **`module/base/button.py`**：基于 OpenCV 的 `Button` 模板匹配类。

### 7. OCR
- **`module/ocr/ocr.py`**：集成 PaddleOCR。关键函数是 `v4timeocr(img)`，用于识别寄养剩余时间。模型目录为 `C:/data/ocr_model/`。
- **`module/ocr/v4_predictor.py`**：V4 时间 OCR 预测器，供 `ocr.py` 调用。

### 8. 日志系统
- **`module/base/unified_logger.py`**：`UnifiedLogger` 单例，使用 `SafeFileHandler` 做线程安全文件写入，并通过 `set_thread_context(device_id, account_id)` 维护线程上下文。
- **`module/base/logger_manager.py`**：向后兼容层，导出 `logger`、`log_queue`、`shutdown_logger()`。
- 日志文件路径格式：`log/{YYYY-MM-DD_HH-MM-SS}.txt`。

## 错误码系统

错误码定义于 **`module/base/error_codes.py`** 中的 `ErrorCode(IntEnum)`。`ErrorCodeManager` 单例会从配置中的 `delay_*` 字段加载用户覆盖值，并提供 `get_delay_minutes(code, is_cloud_mode)`。

| 代码 | 名称 | 默认延迟 | 含义 |
|------|------|----------|------|
| 0 | SUCCESS | 360 分钟 | 寄养完成 |
| 20 | ALREADY_FOSTERED | 30 分钟（可被 OCR 覆盖） | 已在寄养中 |
| 1 | NO_TARGET | 60 分钟 | 没找到寄养坑位 |
| 2 | KICKED | 60 分钟 | 账号冲突 / 被挤号 |
| 4 | GUILD_LEFT | 360 分钟 | 已退寮 |
| 2000 | INVALID_ACCOUNT | 1 分钟 | 登录信息失效 |
| 3000 | STUCK | 60 分钟 | 无法正常进入游戏 |
| 5000 | WRONG_SERVER | 360 分钟 | 服务器/区服错误 |
| 6000 | TREASURE_PAVILION | 1440 分钟（24 小时） | 上架藏宝阁 |
| 7000 | TIMEOUT | 60 分钟 | 任务执行超时 |
| 4001-4008 | FANGKA_* | 600-14400 分钟 | 放卡相关错误 |

## 配置系统

所有配置文件位于 `C:/data/config/` 下：

| 文件 | 格式 | 用途 |
|------|------|------|
| `multi_emulator_config.json` | JSON（`general`、`game`、`delays`） | 主 GUI 配置 |
| `setting.txt` | Python 赋值语句（`key = 'value'`） | 旧版兼容配置 |
| `data.json` | JSON 数组 | 本地任务存储 |
| `log.txt` | 纯文本 | 登录账号信息 |
| `web.txt` | 纯文本 | Web 服务地址 |
| `admin_code.txt` | 纯文本 | 云端 API 管理码 |
| `priority/{user_id}.json` | JSON | 单用户寄养优先级配置 |

**`module/base/config_compat.py`**：统一配置访问层 `ConfigCompat`。`get_config_value(key)` 负责读取 JSON 配置；`get_all_variables()` 会合并新旧两套配置源以兼容旧逻辑。

关键配置项包括：`base_url`、`adb_path`、`screenshot_method`（ADB / IPC）、`ipc_instance_id`、`nemu_folder`、`startyys_type`、`use_state_machine`、`enable_4x_jiyang` 以及所有 `delay_*` 字段。

## 关键设计模式

- **单例模式**：`CloudAPIClient`、`ErrorCodeManager`、`UnifiedLogger`、`GlobalCacheManager` 都通过全局 `_instance` 延迟初始化。
- **线程本地存储**：`adb.py` 中维护设备上下文，`unified_logger.py` 中维护日志上下文，`device_state_manager.py` 中维护设备执行状态。
- **状态机模式**：使用基于枚举的状态 + 转移表，支持超时处理和回滚。
- **多级缓存**：`GlobalCacheManager` 提供 L1（截图，2 秒 TTL）、L2（模板）、L3（OCR）缓存，并支持按设备隔离、线程安全访问。
- **工厂模式**：`jiyang_config.py` 中的 `get_run_function()`，以及 `task.py` 中的 `create_task_from_api_data()`。

## 外部依赖

- **PyQt5**：GUI 框架
- **PaddleOCR / paddle**：OCR 引擎（缺失时会尽量优雅降级）
- **OpenCV（cv2）**：图像处理与模板匹配
- **Win32 API**（`win32gui`、`win32ui`、`win32con`）：高性能截图
- **requests**：云端 API 通信
- **numpy**、**Pillow**：图像处理
- **MuMu Player 12**：安卓模拟器（支持 ADB 或 IPC 截图）

## 文件组织

```
multi_emulator_pyqt.py              # 主 GUI 入口
multi_emulator_pyqt.spec            # PyInstaller 构建配置
start_external_scan_service.py      # 云端扫码服务启动器
requirements.txt                    # Python 依赖
module/
  base/
    task.py                         # 任务类与工厂
    method/
      adb.py                        # ADB 操作（截图、点击、滑动）
      processor.py                  # 任务执行分发
    config_compat.py                # 统一配置访问层
    error_codes.py                  # ErrorCode 枚举与 ErrorCodeManager
    unified_logger.py               # 单例日志器
    logger_manager.py               # 向后兼容日志导出
    button.py                       # Button 模板匹配类
    cloud_api_client.py             # 云端 REST API 客户端
    global_cache_manager.py         # L1/L2/L3 缓存管理器
  jiyang/
    jiyang.py                       # 核心自动化逻辑（run, run_fangka_task）
    jiyang_config.py                # USE_STATE_MACHINE 开关
    state_machine.py                # 状态机核心
    jiyang_states.py                # 各状态实现
    jiyang_state_run.py             # 状态机入口
    jiyang_state_machine_factory.py # 状态机工厂
    asserts.py                      # 所有 Button 模板定义
    fangka_state_machine.py         # 放卡状态机
    saoma_state_machine.py          # 扫码状态机
    lunchbox_state_machine.py       # 饭盒状态机
    external_scan_handler.py        # 外部扫码任务处理
    bottom_detector.py              # 列表顶部/底部检测
    device_state_manager.py         # 线程安全设备状态管理
    parallel_recognizer.py          # 并行模板识别
    data_persistence.py             # 状态持久化
  scheduler/
    multi_device_scheduler.py       # 多设备任务调度器
    task_allocator.py               # 任务分配逻辑
    data_source.py                  # 本地模式数据源
    scheduler_states.py             # 状态枚举与数据结构
  screenshot/
    nemu_ipc.py                     # MuMu IPC 高性能截图
  ocr/
    ocr.py                          # PaddleOCR 集成
    v4_predictor.py                 # V4 时间 OCR 预测器
  adb/
    multi_device_adb.py             # 多设备 ADB 管理
    device_controller.py            # 设备控制操作
    app_controller.py               # 应用启动/关闭控制
  tasks/
    task_manager.py                 # 任务生命周期管理
  utils/                            # 工具函数（file_manager、coordinate_generator 等）
```

外部数据目录为 `C:/data/`，其中包含：
- `config/`：所有配置文件
- `jiyang/`：模板图片
- `ocr_model/`：PaddleOCR 模型

## 协作记忆

### 语言与编码约定
- 后续回复统一使用中文。
- 后续新增的说明文档、分析文档、记忆沉淀内容统一使用中文。
- 所有文本文件读取、写入、创建统一使用 **UTF-8** 编码。
- 在 PowerShell 中优先显式使用 `Get-Content -Encoding utf8`、`Set-Content -Encoding utf8`。
- 在 Python 中优先显式使用 `encoding='utf-8'`。

### 寄养流程记忆

#### 1. 入口与分发链路
- `multi_emulator_pyqt.py` 导入的是 `module.base.method.processor.execute`，这是 GUI / 云端风格执行链路的主入口。
- `processor.execute(task, skip_json_write=False, force_task_type=None)` 会根据任务时间判断执行寄养还是放卡；如果两个时间都到了，寄养优先。
- `processor.py` 中寄养入口通过 `module.jiyang.jiyang_config.get_run_function()` 获取，因此这条链路会受 `use_state_machine` 配置影响。
- `module/scheduler/multi_device_scheduler.py` 的本地多设备调度链路并不会走 `processor.py`；它会调用 `TaskManager.execute_jiyang_task()`。
- `TaskManager` 当前是直接导入 `module.jiyang.jiyang.run`，也就是传统版寄养流程。
- 结论：本地多设备调度链路实际绑定的是**传统版寄养实现**；`processor.py` 这条链路才可能在传统版和状态机版之间切换。

#### 2. 任务就绪条件
- 寄养任务是否到点由 `task.target_time` 控制，核心判断是 `task.is_time_exceeded()`。
- 放卡任务是否到点由 `task.card_time` 控制。
- `task.skip_periods` 可将任务推迟到跳过时段的边界时间；`MultiDeviceScheduler._execute_task_on_device()` 会把这个边界时间写回 `data.json`。

#### 3. 传统版寄养主流程（`module/jiyang/jiyang.py::run`）
- `run(ji)` 开始后会先做设备上下文修正、模板预加载、账号日志初始化、任务内状态清理、登录数据完整性检查。
- 然后会调用 `adb_delete_folder_device()` 清理模拟器侧数据，调用 `push_userdata_device(ji.id)` 推送当前账号登录数据，再按 `startyys_type` / `startyys_jian_rong` 启动阴阳师。
- 早期启动 / 登录循环主要处理：
  - 登录异常、信息失效：`wy`、`shixiao`，返回 `2000`
  - 藏宝阁：`cangbaoge`，返回 `6000`
  - 挤号：`jihao`，返回 `2`
  - 各类协议和弹窗清理：`accept`、`accept1`、`cha3`、`quxiao`、`bind`、`close`、`jixu`、`jiachengif`、`dkjiacheng`、`xsjujue`
- 进入游戏主页并看到 `jiacheng` 后，代码会进入正式的寄养导航循环。

#### 4. 寄养前导航循环
- 这一层循环的职责是把账号稳定带到可执行寄养的界面，同时持续清理干扰弹窗。
- `liao*` 一组按钮可以视为寮/好友相关入口锚点。
- 如果 `friend_request == "是"` 且本次任务还没执行过好友申请处理，就会先执行 `execute_friend_request_flow()`。
- 如果检测到 `tag`，可能会进入 `lunchbox_state_machine.execute_lunchbox_if_needed()` 处理饭盒逻辑；饭盒成功/失败有独立标记，避免直接污染寄养主状态。
- 如果出现 `aal` 但没有 `jiyang`，会判定为“已经寄养”，返回 `20`，并尽量携带时间截图。
- 如果检测到 `tuiliao`，返回 `4`。
- 如果检测到 `enter_jiejie`，则进入优化版寄养目标选择逻辑。

#### 5. 目标扫描与选择（`module/jiyang/jiyang_optimized.py`）
- 当前正常寄养成功路径，主要依赖的是 `optimized_jiyang_logic(ji)`，而不是老的 `find_target()`。
- 模式优先级大致如下：
  - `勾玉` / `勾玉优先`：优先 `6x太鼓`，其次 `5x太鼓`
  - `体力` / `体力优先`：优先 `6x斗鱼`，其次 `5x斗鱼`
  - `6x太鼓`：只接受 `6x太鼓`，其他类型优先级会被打成 `999`
  - `自定义优先级`：使用 `task.custom_priority`
- 当 `kuaqu == "是"` 时，会启用跨区优先扫描。优化流程可能先扫本区首页顶级目标，再切跨区、刷新列表、继续扫描，必要时再回本区补扫。
- 优化扫描逻辑有两个关键保护：
  - `6x太鼓` 需要额外看到 `sure_6xtg` 才确认是真目标
  - `4x/5x太鼓` 会做 LAB 颜色校验，避免灰度模板误判
- 优化寄养逻辑的返回值约定：
  - `0`：寄养动作确认成功
  - `1`：最终没找到可用目标，或最终失败
  - `2`：扫描/执行过程中被挤号
  - `100`：坑位被占、需要回退重试

#### 6. 最终寄养确认动作（`module/jiyang/jiyang.py::start`）
- `start(oo)` 是底层“点击坑位并确认寄养”的执行器，并且带了 `xsjujue` 后台监控。
- 它主要围绕 `sure`、`sure2`、`enter_jiejie`、`aal` 和挤号检测循环：
  - 找到 `sure` 后点击，再按需要点击 `sure2`
  - 点击确认后会把 `finishe_tag` 置为成功确认态
  - 如果确认后连续几次都找不到寄养界面，判定寄养完成，返回 `0`
  - 如果重试/超时次数过多，返回 `1`
  - 如果出现 `jihao`，返回 `2`

#### 7. 成功校验与持久化
- 当 `optimized_jiyang_logic()` 返回 `0` 后，`run()` 并不会立刻盲信，而是进入回退校验：
  - 尝试回到主/tag界面
  - 重新进入相关页面
  - 通过“出现 `aal` 且不出现 `jiyang`”来确认寄养真的成功
- 确认成功后，会递增 `ji.fostered_count`，并通过 `module/jiyang/data_persistence.py::update_fostered_count()` 写回 `data.json`。
- 然后关闭游戏、清理模拟器侧数据，并返回 `0`。

#### 8. 关键非零返回码
- `20`：已寄养。通常会尽量带时间截图。常见触发场景：
  - 出现 `aal` 但没有 `jiyang`
  - stuck 分支 OCR 识别出有效的寄养剩余时间
  - 循环超时后综合判定账号其实已在寄养中
- `1`：没找到目标、坑位被占、回退失败等
- `2`：被挤号 / 账号冲突
- `4`：检测到退寮
- `2000`：登录数据异常 / 账号异常
- `3000`：卡住，且 OCR 补救失败
- `5000`：进错区 / 进入创建角色页面
- `6000`：检测到藏宝阁

#### 9. 寄养结束后的时间回写规则
- 在 `processor.py` 这条链路里：
  - `0` -> `delay_success`
  - `1` -> `delay_no_target`
  - `2` -> `delay_kicked`
  - `20` -> 先对 `img` 做 `v4timeocr(img)`，识别成功后用 `add_delay(time_str)`，失败则退回 `delay_time_limit`
  - `4` -> 本地模式用 `delay_tuiliao`，云端模式通过 `ErrorCodeManager`
  - `2000` -> `delay_invalid`
  - `3000` -> `delay_error`
  - `6000` -> 通过 `ErrorCodeManager` 取藏宝阁延迟
- 本地 `processor.py` 会通过 `update_single_task_in_datafile()` 把更新后的寄养时间写回 `data.json`。
- 云端执行会调用 `execute(task, True, task_type)`，下一次执行时间主要由云端执行器 `DeviceTaskExecutor._update_task_time_to_server()` 处理。
- `MultiDeviceScheduler` 还有自己的一套本地时间回写逻辑，并不依赖 `processor.py`。

#### 10. 状态机补充说明
- `module/jiyang/jiyang_state_run.py` 通过 `create_jiyang_state_machine().run(ji)` 执行状态机版寄养。
- 状态机会把寄养流程拆成：
  - `INIT -> STARTING_APP -> LOGIN -> SELECT_SERVER -> MAIN_MENU -> ENTERING_JIEJIE -> JIEJIE_MAIN -> ENTERING_JIYANG -> JIYANG_LIST -> ANALYZING_TARGETS -> SELECTING_TARGET -> CONFIRMING_JIYANG -> 结果状态`
- 当前状态机实现仍然复用了传统流程里的 `find_target()`、`start()` 等辅助函数，因此它还不是完全独立的一套执行栈。
- 因为 `TaskManager` 现在直接导入 `module.jiyang.jiyang.run`，所以即使 `use_state_machine=True`，本地多设备调度链路也不会自动切换到状态机版。
