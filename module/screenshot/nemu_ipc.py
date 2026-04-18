#!/usr/bin/env python3
"""
MuMu Player 12 IPC截图实现
基于 external_renderer_ipc.dll 的高性能截图方案
"""

import asyncio
import os
import ctypes
import time
import threading
from functools import partial
import sys
import numpy as np
import cv2


class NemuIpcIncompatible(Exception):
    pass


class NemuIpcError(Exception):
    pass


class CaptureStd:
    """
    Capture stdout and stderr from both python and C library
    https://stackoverflow.com/questions/5081657/how-do-i-prevent-a-c-shared-library-to-print-on-stdout-in-python/17954769
    """

    def __init__(self):
        self.stdout = b''
        self.stderr = b''
        self._skip_redirect = False  # PyQt5无控制台模式下stdout/stderr可能为None

    def _redirect_stdout(self, to):
        sys.stdout.close()
        os.dup2(to, self.fdout)
        sys.stdout = os.fdopen(self.fdout, 'w')

    def _redirect_stderr(self, to):
        sys.stderr.close()
        os.dup2(to, self.fderr)
        sys.stderr = os.fdopen(self.fderr, 'w')

    def __enter__(self):
        # 检查 stdout/stderr 是否可用（PyQt5无控制台模式下可能为None）
        if sys.stdout is None or sys.stderr is None:
            self._skip_redirect = True
            return self
        if not hasattr(sys.stdout, 'fileno') or not hasattr(sys.stderr, 'fileno'):
            self._skip_redirect = True
            return self

        try:
            self.fdout = sys.stdout.fileno()
            self.fderr = sys.stderr.fileno()
        except (AttributeError, OSError, ValueError):
            # fileno() 可能因为流被关闭等原因抛出异常
            self._skip_redirect = True
            return self

        self.reader_out, self.writer_out = os.pipe()
        self.reader_err, self.writer_err = os.pipe()
        self.old_stdout = os.dup(self.fdout)
        self.old_stderr = os.dup(self.fderr)

        file_out = os.fdopen(self.writer_out, 'w')
        file_err = os.fdopen(self.writer_err, 'w')
        self._redirect_stdout(to=file_out.fileno())
        self._redirect_stderr(to=file_err.fileno())
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._skip_redirect:
            return

        self._redirect_stdout(to=self.old_stdout)
        self._redirect_stderr(to=self.old_stderr)
        os.close(self.old_stdout)
        os.close(self.old_stderr)

        self.stdout = self.recvall(self.reader_out)
        self.stderr = self.recvall(self.reader_err)
        os.close(self.reader_out)
        os.close(self.reader_err)

    @staticmethod
    def recvall(reader, length=1024) -> bytes:
        fragments = []
        while 1:
            chunk = os.read(reader, length)
            if chunk:
                fragments.append(chunk)
            else:
                break
        output = b''.join(fragments)
        return output


class CaptureNemuIpc(CaptureStd):
    instance = None

    def __init__(self, logger):
        super().__init__()
        self.logger = logger

    def is_capturing(self):
        """
        Only capture at the topmost wrapper to avoid nested capturing
        If a capture is ongoing, this instance does nothing
        """
        cls = self.__class__
        return isinstance(cls.instance, cls) and cls.instance != self

    def __enter__(self):
        if self.is_capturing():
            return self
        super().__enter__()
        CaptureNemuIpc.instance = self
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.is_capturing():
            return

        CaptureNemuIpc.instance = None
        super().__exit__(exc_type, exc_val, exc_tb)

        self.check_stdout()
        self.check_stderr()

    def check_stdout(self):
        if not self.stdout:
            return
        self.logger.info(f'NemuIpc stdout: {self.stdout}')

    def check_stderr(self):
        if not self.stderr:
            return
        self.logger.error(f'NemuIpc stderr: {self.stderr}')

        # Calling an old MuMu12 player
        # Tested on 3.4.0
        # b'nemu_capture_display rpc error: 1783\r\n'
        # Tested on 3.7.3
        # b'nemu_capture_display rpc error: 1745\r\n'
        if b'error: 1783' in self.stderr or b'error: 1745' in self.stderr:
            raise NemuIpcIncompatible(
                f'NemuIpc requires MuMu12 version >= 3.8.13, please check your version')
        # contact_id incorrect
        # b'nemu_capture_display cannot find rpc connection\r\n'
        if b'cannot find rpc connection' in self.stderr:
            raise NemuIpcError(self.stderr)
        # Emulator died
        # b'nemu_capture_display rpc error: 1722\r\n'
        # MuMuVMMSVC.exe died
        # b'nemu_capture_display rpc error: 1726\r\n'
        # No idea how to handle yet
        if b'error: 1722' in self.stderr or b'error: 1726' in self.stderr:
            raise NemuIpcError('Emulator instance is probably dead')


class NemuClient:
    connections = dict()
    _connections_lock = threading.Lock()

    @staticmethod
    def get_instance(nemu_folder, instance_id, logger):
        with NemuClient._connections_lock:
            for (k, v) in NemuClient.connections.items():
                if v.nemu_folder == nemu_folder and v.instance_id == instance_id:
                    return v
            key = nemu_folder + str(instance_id)
            NemuClient.connections[key] = NemuClient(nemu_folder, instance_id, logger)
            return NemuClient.connections[key]

    @staticmethod
    def release_instance(nemu_folder, instance_id):
        with NemuClient._connections_lock:
            for (k, v) in NemuClient.connections.items():
                if v.nemu_folder == nemu_folder and v.instance_id == instance_id:
                    v.disconnect()
                    del NemuClient.connections[k]
                    return

    def __init__(self, nemu_folder, instance_id, logger, display_id=0, direct_dll_path=None):
        self.lib = None
        self._ev = asyncio.new_event_loop()
        self.nemu_folder = nemu_folder
        self.instance_id = instance_id
        self.logger = logger
        self.display_id = display_id
        self.direct_dll_path = direct_dll_path
        
        # try to load dll from various path
        list_dll = []
        
        # 如果提供了直接的DLL路径，优先使用它
        if direct_dll_path and os.path.exists(direct_dll_path):
            list_dll.append(direct_dll_path)
        
        # 如果nemu_folder有效，添加标准路径
        if nemu_folder and nemu_folder != "__DIRECT_DLL__":
            list_dll.extend([
                # MuMuPlayer12
                os.path.abspath(os.path.join(nemu_folder, './shell/sdk/external_renderer_ipc.dll')),
                # MuMuPlayer12 5.0
                os.path.abspath(os.path.join(nemu_folder, './nx_device/12.0/shell/sdk/external_renderer_ipc.dll')),
                # MuMuPlayer12 nx_main folder
                os.path.abspath(os.path.join(nemu_folder, './nx_main/sdk/external_renderer_ipc.dll')),
            ])
        
        ipc_dll = ''
        for ipc_dll in list_dll:
            if not os.path.exists(ipc_dll):
                continue
            try:
                self.lib = ctypes.CDLL(ipc_dll)
                break
            except OSError as e:
                self.logger.error(e.__str__())
                self.logger.error(f'ipc_dll={ipc_dll} exists, but cannot be loaded')
                continue
        if not self.lib:
            self.logger.error("NemuIpc requires MuMu12 version >= 3.8.13, please check your version.")
            self.logger.error(f'None of the following path exists')
            for path in list_dll:
                self.logger.error(f'  {path}')
            raise NemuIpcIncompatible("Please check your MuMu Player 12 version and install path in BAAS settings.")

        self.logger.info('NemuIpcImpl init')
        self.logger.info(f'nemu_folder = {nemu_folder}')
        self.logger.info(f'ipc_dll     = {ipc_dll}')
        self.logger.info(f'instance_id = {instance_id}')
        self.logger.info(f'display_id  = {display_id}')

        self.connect_id: int = 0
        self.width = 0
        self.height = 0

    def connect(self):
        if self.connect_id > 0:
            return

        # 直接使用传入的nemu_folder，不进行任何自动纠错
        nemu_folder_for_connect = self.nemu_folder
        
        # 如果是直接DLL路径模式，也不进行自动查找
        if self.nemu_folder == "__DIRECT_DLL__":
            # 报错，不支持直接DLL路径模式，必须配置nemu_folder
            raise NemuIpcError(
                "Must configure nemu_folder in settings. Direct DLL path mode is not supported."
            )

        connect_id = self.ev_run_sync(
            self.lib.nemu_connect,
            nemu_folder_for_connect, self.instance_id
        )
        if connect_id == 0:
            raise NemuIpcError(
                f'Connection failed, please check if nemu_folder ({nemu_folder_for_connect}) is correct and emulator is running'
            )

        self.connect_id = connect_id

        NemuClient.connections[self.connect_id] = self
        # logger.info(f'NemuIpc connected: {self.connect_id}')

    def disconnect(self):
        if self.connect_id == 0:
            return

        self.ev_run_sync(
            self.lib.nemu_disconnect,
            self.connect_id
        )

        # logger.info(f'NemuIpc disconnected: {self.connect_id}')
        self.connect_id = 0

    def reconnect(self):
        self.disconnect()
        self.connect()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()

    async def ev_run_async(self, func, *args, timeout=0.15, **kwargs):
        """
        Args:
            func: Sync function to call
            *args:
            timeout:
            **kwargs:

        Raises:
            asyncio.TimeoutError: If function call timeout
        """
        func_wrapped = partial(func, *args, **kwargs)
        # Increased timeout for slow PCs
        # Default screenshot interval is 0.2s, so a 0.15s timeout would have a fast retry without extra time costs
        result = await asyncio.wait_for(self._ev.run_in_executor(None, func_wrapped), timeout=timeout)
        return result

    def ev_run_sync(self, func, *args, **kwargs):
        """
        Args:
            func: Sync function to call
            *args:
            **kwargs:

        Raises:
            asyncio.TimeoutError: If function call timeout
            NemuIpcIncompatible:
            NemuIpcError
        """
        result = self._ev.run_until_complete(self.ev_run_async(func, *args, **kwargs))

        err = False
        if func.__name__ == 'nemu_connect':
            if result == 0:
                err = True
        else:
            if result > 0:
                err = True
        # Get to actual error message printed in std
        if err:
            self.logger.warning(f'Failed to call {func.__name__}, result={result}')
            with CaptureNemuIpc(self.logger):
                result = self._ev.run_until_complete(self.ev_run_async(func, *args, **kwargs))

        return result

    def get_resolution(self):
        """
        Get emulator resolution, `self.width` and `self.height` will be set
        """
        if self.connect_id == 0:
            self.connect()

        width_ptr = ctypes.pointer(ctypes.c_int(0))
        height_ptr = ctypes.pointer(ctypes.c_int(0))
        nullptr = ctypes.POINTER(ctypes.c_int)()

        ret = self.ev_run_sync(
            self.lib.nemu_capture_display,
            self.connect_id, self.display_id, 0, width_ptr, height_ptr, nullptr
        )
        if ret > 0:
            raise NemuIpcError('nemu_capture_display failed during get_resolution()')
        self.width = width_ptr.contents.value
        self.height = height_ptr.contents.value

    def screenshot(self, timeout=0.15):
        """
        Returns:
            np.ndarray: Image array in RGB color space
        """
        if self.connect_id == 0:
            self.connect()

        self.get_resolution()

        width_ptr = ctypes.pointer(ctypes.c_int(self.width))
        height_ptr = ctypes.pointer(ctypes.c_int(self.height))
        length = self.width * self.height * 4
        pixels_pointer = ctypes.pointer((ctypes.c_ubyte * length)())

        ret = self.ev_run_sync(
            self.lib.nemu_capture_display,
            self.connect_id, self.display_id, length, width_ptr, height_ptr, pixels_pointer,
            timeout=timeout,
        )
        if ret > 0:
            raise NemuIpcError('nemu_capture_display failed during screenshot()')

        # 转换为numpy数组
        image = np.ctypeslib.as_array(pixels_pointer.contents).reshape((self.height, self.width, 4))
        
        # NemuIPC返回的是RGBA格式，需要转换为BGR
        image = cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
        
        # 翻转图像（NemuIPC返回的图像是倒置的）
        cv2.flip(image, 0, dst=image)
        
        return image

    def down(self, x, y):
        """
        Contact down, continuous contact down will be considered as swipe
        """
        if self.connect_id == 0:
            self.connect()
        if self.height == 0:
            self.get_resolution()

        ret = self.ev_run_sync(
            self.lib.nemu_input_event_touch_down,
            self.connect_id, self.display_id, x, y
        )
        if ret > 0:
            raise NemuIpcError('nemu_input_event_touch_down failed')

    def up(self):
        """
        Contact up
        """
        if self.connect_id == 0:
            self.connect()

        ret = self.ev_run_sync(
            self.lib.nemu_input_event_touch_up,
            self.connect_id, self.display_id
        )
        if ret > 0:
            raise NemuIpcError('nemu_input_event_touch_up failed')

    @staticmethod
    def serial_to_id(serial: str):
        """
        Predict instance ID from serial
        E.g.
            "127.0.0.1:16384" -> 0
            "127.0.0.1:16416" -> 1
            Port from 16414 to 16418 -> 1

        Returns:
             int: instance_id, or None if failed to predict
        """
        try:
            port = int(serial.split(':')[1])
        except (IndexError, ValueError):
            return None
        if port >= 16384 and port < 16384 + 32 * 32:
            index, offset = divmod(port - 16384 + 16, 32)
            offset -= 16
            if 0 <= index < 32 and offset in [-2, -1, 0, 1, 2]:
                return index
        if port >= 5555 and port < 5555 + 32:
            index, offset = divmod(port - 5555, 2)
            if 0 <= index < 32 and offset in [0, 1]:
                return index