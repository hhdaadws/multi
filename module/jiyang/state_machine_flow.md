# 寄养状态机流程图

## 状态定义

### 1. 初始化阶段
- **INIT** (初始状态)
  - 清空队列，初始化变量
  - → STARTING_APP

### 2. 启动登录阶段
- **STARTING_APP** (启动应用)
  - 检查并启动游戏应用
  - → LOGIN (成功启动)
  - → BLOCKED (卡住)

- **LOGIN** (登录)
  - 点击樱之华图标，处理登录界面
  - → SELECT_SERVER (需要选服)
  - → MAIN_MENU (已登录)
  - → KICKED_OUT (被挤号)
  - → BLOCKED (卡住)

- **SELECT_SERVER** (选择服务器)
  - 验证并选择正确的服务器
  - → MAIN_MENU (选择完成)
  - → KICKED_OUT (被挤号)
  - → BLOCKED (卡住)

### 3. 导航阶段
- **MAIN_MENU** (主菜单)
  - 在游戏主界面
  - → ENTERING_JIEJIE

- **ENTERING_JIEJIE** (进入结界)
  - 点击进入结界，处理弹窗
  - → JIEJIE_MAIN

- **JIEJIE_MAIN** (结界主界面)
  - 在结界主界面，准备进入寄养
  - → ENTERING_JIYANG

### 4. 寄养执行阶段
- **ENTERING_JIYANG** (进入寄养)
  - 点击寄养按钮，进入寄养界面
  - → JIYANG_LIST

- **JIYANG_LIST** (寄养列表)
  - 扫描可用的寄养位置
  - → ANALYZING_TARGETS (找到目标)
  - → JIYANG_FAILED (超过重试次数)

- **ANALYZING_TARGETS** (分析目标)
  - 根据优先级分析和排序目标
  - → SELECTING_TARGET (选中目标)
  - → JIYANG_FAILED (无合适目标)

- **SELECTING_TARGET** (选择目标)
  - 点击选中的寄养目标
  - → CONFIRMING_JIYANG

- **CONFIRMING_JIYANG** (确认寄养)
  - 点击确定，处理候补式神
  - → JIYANG_SUCCESS (成功)
  - → JIYANG_FAILED (失败)

### 5. 结果阶段
- **JIYANG_SUCCESS** (寄养成功)
  - 保存截图，记录成功
  - → COMPLETED

- **JIYANG_FAILED** (寄养失败)
  - 记录失败原因
  - → COMPLETED

### 6. 异常状态
- **ERROR** (错误)
  - 发生未预期的错误
  - 终止状态

- **BLOCKED** (卡住)
  - 检测到程序卡住
  - → COMPLETED

- **KICKED_OUT** (被挤号)
  - 检测到账号在其他设备登录
  - → COMPLETED

### 7. 结束状态
- **COMPLETED** (完成)
  - 寄养流程结束
  - 终止状态

## 状态转换条件

1. **is_app_running**: 检查应用是否在运行
2. **is_logged_in**: 检查是否已登录
3. **is_in_correct_server**: 检查是否在正确服务器
4. **is_kicked_out**: 检查是否被挤号
5. **is_blocked**: 检查是否卡住
6. **has_jiyang_targets**: 检查是否有寄养目标
7. **is_jiyang_completed**: 检查寄养是否完成

## 返回值说明

- **0**: 寄养成功
- **1**: 寄养失败（未找到合适目标等）
- **2**: 被挤号
- **20**: 已经寄养（无需操作）
- **3000**: 程序卡住

## 使用方法

```python
from module.jiyang.jiyang_state_machine_factory import run_jiyang_with_state_machine

# 运行寄养任务
result = run_jiyang_with_state_machine(ji)
```

## 扩展说明

### 添加新状态
1. 在 `JiyangState` 枚举中添加新状态
2. 创建继承自 `State` 的新状态类
3. 实现 `enter`、`execute`、`exit` 方法
4. 定义状态转换条件
5. 在工厂函数中添加新状态

### 修改状态转换逻辑
1. 在状态的 `__init__` 方法中使用 `add_transition` 添加转换条件
2. 在 `execute` 方法中返回下一个状态（可选）
3. 实现条件判断函数

### 调试和日志
- 每个状态转换都会记录日志
- 状态历史保存在 `state_history` 中
- 可以通过日志追踪状态机执行流程