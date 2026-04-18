# CLAUDE.md
中文回答
This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

### Install Dependencies
```bash
pip install -r requirements.txt
```

### Run the Application
```bash
python multi_emulator_pyqt.py
```

### Run Tests
```bash
python simple_test.py                   # Module import smoke test
python simple_color_detection_test.py   # Color detection verification
```
No formal test framework (pytest/unittest) is used.

### Build Executable
```bash
pyinstaller multi_emulator_pyqt.spec
```
Output goes to `dist/multi_emulator_pyqt/`.

### Other Entry Points
```bash
python start_external_scan_service.py   # Cloud-mode QR scan task loop
python shouquan.py                      # Authorization API utility
```

## Architecture

A Python automation system for the game "阴阳师" (Onmyoji), managing foster (寄养) and card placement (放卡) tasks across multiple Android emulator instances.

### 1. GUI Layer
- **`multi_emulator_pyqt.py`** — PyQt5 interface for multi-emulator management, task editing, log display, and device configuration. Primary entry point.

### 2. Task Management
- **`module/base/task.py`** — `task` class with scheduling fields (`target_time`, `card_time`), expiration, skip periods.
- **`module/tasks/task_manager.py`** — Task lifecycle management.
- **`module/base/cloud_api_client.py`** — `CloudAPIClient` singleton for REST API (fetching/updating tasks, scan tasks).
- Two execution modes: **local** (reads `C:/data/config/data.json`) and **cloud** (REST API with admin code auth).

### 3. Scheduler
- **`module/scheduler/multi_device_scheduler.py`** — Coordinates tasks across emulator instances via `ThreadPoolExecutor`.
- **`module/scheduler/task_allocator.py`** — Task distribution with load-balanced strategy.

### 4. Task Processor
- **`module/base/method/processor.py`** — `execute(task, skip_json_write, force_task_type)` is the central dispatch:
  - Foster tasks → `jiyang.run(task)` → returns `(result_code, screenshot)`
  - Card tasks → `jiyang.run_fangka_task(task)` → returns `result_code`
  - Maps result codes to delay times via `ErrorCodeManager`, updates `task.target_time`
  - Cloud mode uses `skip_json_write=True` and `force_task_type` to bypass time checks

### 5. Game Automation (`module/jiyang/`)
- **`jiyang.py`** — Core automation engine: `run(task)` for foster, `run_fangka_task(task)` for card placement. Handles login, ADB interactions, template matching, OCR, priority-based target selection.
- **`jiyang_config.py`** — `USE_STATE_MACHINE` flag selects traditional vs state machine execution. `get_run_function()` returns the appropriate runner.
- **`jiyang_optimized.py`** — Optimized version with multi-threaded scanning.
- **State machines:** `fangka_state_machine.py` (card placement), `saoma_state_machine.py` (QR scanning), `lunchbox_state_machine.py` (lunchbox). Main foster flow: `state_machine.py` / `jiyang_states.py` / `jiyang_state_run.py`. Factory: `jiyang_state_machine_factory.py`. Documentation: `state_machine_flow.md`, `状态机迁移说明.md`.
- **`asserts.py`** — All `Button` template definitions. Template images stored at `C:/data/jiyang/`.
- **`bottom_detector.py`** — List scroll position detection (top/bottom).
- **`external_scan_handler.py`** — `ExternalScanHandler` for cloud QR scanning service.
- **`device_state_manager.py`** — Thread-safe per-device state isolation for multi-device execution.
- **`parallel_recognizer.py`** — `OptimizedJiyangScanner` for parallel template recognition.

### 6. Device Interface
- **`module/base/method/adb.py`** — ADB operations: `screenshot()`, `tap()`, `swipe_down()`, `start_yys()`, `close_yys()`. Thread-local device context via `set_current_adb_device()` / `get_current_adb_device()`.
- **`module/screenshot/nemu_ipc.py`** — High-performance screenshots via MuMu Player 12's `external_renderer_ipc.dll` (IPC, bypasses ADB).
- **`module/adb/multi_device_adb.py`** — Multi-device ADB coordination.
- **`module/base/button.py`** — `Button` class for OpenCV template matching.

### 7. OCR
- **`module/ocr/ocr.py`** — PaddleOCR integration. Key function: `v4timeocr(img)` for remaining foster time recognition. Models at `C:/data/ocr_model/`.
- **`module/ocr/v4_predictor.py`** — V4 time OCR predictor, used by `ocr.py`.

### 8. Logging
- **`module/base/unified_logger.py`** — `UnifiedLogger` singleton with `SafeFileHandler` (thread-safe file I/O), thread-local context via `set_thread_context(device_id, account_id)`.
- **`module/base/logger_manager.py`** — Backward-compat wrapper exporting `logger`, `log_queue`, `shutdown_logger()`.
- Log files: `log/{YYYY-MM-DD_HH-MM-SS}.txt`.

## Error Code System

Defined in **`module/base/error_codes.py`** as `ErrorCode(IntEnum)`. `ErrorCodeManager` singleton loads user overrides from config (`delay_*` keys) and provides `get_delay_minutes(code, is_cloud_mode)`.

| Code | Name | Default Delay | Meaning |
|------|------|---------------|---------|
| 0 | SUCCESS | 360 min | Foster completed |
| 20 | ALREADY_FOSTERED | 30 min (OCR override) | Already fostering |
| 1 | NO_TARGET | 60 min | No foster slot found |
| 2 | KICKED | 60 min | Account conflict |
| 4 | GUILD_LEFT | 360 min | Left the guild |
| 2000 | INVALID_ACCOUNT | 1 min | Login invalid |
| 3000 | STUCK | 60 min | Cannot enter game |
| 5000 | WRONG_SERVER | 360 min | Wrong server/region |
| 6000 | TREASURE_PAVILION | 1440 min (24h) | Listed in marketplace |
| 7000 | TIMEOUT | 60 min | Task execution timeout |
| 4001-4008 | FANGKA_* | 600-14400 min | Card placement errors |

## Configuration System

All config files under `C:/data/config/`:

| File | Format | Purpose |
|------|--------|---------|
| `multi_emulator_config.json` | JSON (`general`, `game`, `delays`) | Primary GUI config |
| `setting.txt` | Python assignment lines (`key = 'value'`) | Legacy config (fallback) |
| `data.json` | JSON array | Local task storage |
| `log.txt` | Plain text | Login credentials |
| `web.txt` | Plain text | Web server URL |
| `admin_code.txt` | Plain text | Admin code for cloud API |
| `priority/{user_id}.json` | JSON | Per-user foster target priority |

**`module/base/config_compat.py`** — `ConfigCompat` as unified access layer. `get_config_value(key)` reads JSON config; `get_all_variables()` merges both sources for backward compatibility.

Key config keys: `base_url`, `adb_path`, `screenshot_method` (ADB/IPC), `ipc_instance_id`, `nemu_folder`, `startyys_type`, `use_state_machine`, `enable_4x_jiyang`, and all `delay_*` keys.

## Key Patterns

- **Singletons**: `CloudAPIClient`, `ErrorCodeManager`, `UnifiedLogger`, `GlobalCacheManager` — all use global `_instance` with lazy init
- **Thread-local storage**: Device context in `adb.py`, logger context in `unified_logger.py`, device state in `device_state_manager.py`
- **State machines**: Enum-based states with transition tables, timeout handling, rollback support
- **Multi-level caching**: `GlobalCacheManager` with L1 (screenshot, 2s TTL), L2 (template), L3 (OCR) — thread-safe with per-device isolation
- **Factory pattern**: `get_run_function()` in `jiyang_config.py`, `create_task_from_api_data()` in `task.py`

## External Dependencies

- **PyQt5** — GUI framework
- **PaddleOCR / paddle** — OCR engine (gracefully degrades if unavailable)
- **OpenCV (cv2)** — Image processing and template matching
- **Win32 API** (`win32gui`, `win32ui`, `win32con`) — High-performance screenshot capture
- **requests** — Cloud API communication
- **numpy**, **Pillow** — Image manipulation
- **MuMu Player 12** — Android emulator (ADB or IPC screenshot support)

## File Organization

```
multi_emulator_pyqt.py              # Main GUI entry point
multi_emulator_pyqt.spec            # PyInstaller build spec
start_external_scan_service.py      # Cloud scan service launcher
requirements.txt                    # Python dependencies
module/
  base/
    task.py                         # Task class & factory
    method/
      adb.py                        # ADB operations (screenshot, tap, swipe)
      processor.py                  # Task execution dispatch
    config_compat.py                # Unified config access layer
    error_codes.py                  # ErrorCode enum + ErrorCodeManager
    unified_logger.py               # Singleton logger
    logger_manager.py               # Backward-compat logger exports
    button.py                       # Button template matching class
    cloud_api_client.py             # Cloud REST API client
    global_cache_manager.py         # L1/L2/L3 cache manager
  jiyang/
    jiyang.py                       # Core automation (run, run_fangka_task)
    jiyang_config.py                # USE_STATE_MACHINE flag
    state_machine.py                # State machine core engine
    jiyang_states.py                # All state implementations
    jiyang_state_run.py             # State machine entry point
    jiyang_state_machine_factory.py # State machine factory
    asserts.py                      # All Button template definitions
    fangka_state_machine.py         # Card placement state machine
    saoma_state_machine.py          # QR scan state machine
    lunchbox_state_machine.py       # Lunchbox state machine
    external_scan_handler.py        # External scan task handler
    bottom_detector.py              # List scroll position detection
    device_state_manager.py         # Thread-safe device state
    parallel_recognizer.py          # Parallel template recognition
    data_persistence.py             # State persistence
  scheduler/
    multi_device_scheduler.py       # Multi-device task coordinator
    task_allocator.py               # Task distribution logic
    data_source.py                  # LocalDataSource for local mode
    scheduler_states.py             # State enums and data classes
  screenshot/
    nemu_ipc.py                     # MuMu IPC high-perf screenshots
  ocr/
    ocr.py                          # PaddleOCR integration
    v4_predictor.py                 # V4 time OCR predictor
  adb/
    multi_device_adb.py             # Multi-device ADB management
    device_controller.py            # Device control operations
    app_controller.py               # App launch/close control
  tasks/
    task_manager.py                 # Task lifecycle management
  utils/                            # Utilities (file_manager, coordinate_generator, etc.)
```

External data directory: `C:/data/` — contains `config/` (all configuration), `jiyang/` (template images), `ocr_model/` (PaddleOCR models).
