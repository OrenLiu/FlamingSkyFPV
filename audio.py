"""发令声（三期竞速）：三角波合成（纯函数可测）+ mixer 播放（失败静默降级）。

合成参数单一事实源在 race.py（BEEP_FREQ 等）；播放层 pygame.mixer/sndarray
初始化失败（无声环境/无音频设备）→ ok=False、play 静默 no-op，发令时间线
仍按仿真时钟推进（画面文字提示兜底，设计 §4.5）。"""
import logging

import numpy as np

from race import BEEP_DUR, FINAL_BEEP_DUR, FINAL_BEEP_FREQ

log = logging.getLogger(__name__)

RATE = 44100     # 采样率（pygame.mixer pre_init 同值）


def triangle_wave(freq, dur_s, rate=RATE, amp=0.6) -> np.ndarray:
    """三角波 [-amp, amp]：s = amp·(4·|frac(f·t) − 0.5| − 1)"""
    t = np.arange(int(round(dur_s * rate))) / rate
    return amp * (4.0 * np.abs(np.mod(freq * t, 1.0) - 0.5) - 1.0)


def beep_i16(freq, dur_s=BEEP_DUR, rate=RATE, amp=0.6) -> np.ndarray:
    """int16 单声道采样（播放层转立体声）"""
    w = triangle_wave(freq, dur_s, rate, amp)
    return (w * 32767.0).astype(np.int16)


class BeepPlayer:
    """pygame.mixer 播放器；init 失败（无声环境）→ ok=False，play 静默 no-op"""

    def __init__(self):
        self.ok = False
        try:
            import pygame
            if pygame.mixer.get_init() is None:
                pygame.mixer.pre_init(RATE, -16, 2, 512)
                pygame.mixer.init()
            self._pygame = pygame
            self.ok = True
        except Exception as e:
            log.warning("mixer 初始化失败，发令声降级为静默: %s", e)

    def play(self, freq, dur_s=None):
        """异步播放一声（不阻塞主循环；任何失败仅告警）。dur_s=None 时
        按频率自动选时长：终声频率→FINAL_BEEP_DUR，其余→BEEP_DUR"""
        if dur_s is None:
            dur_s = FINAL_BEEP_DUR if freq == FINAL_BEEP_FREQ else BEEP_DUR
        if not self.ok:
            return
        try:
            mono = beep_i16(freq, dur_s)
            stereo = np.column_stack((mono, mono))
            self._pygame.sndarray.make_sound(stereo).play()
        except Exception as e:
            log.warning("发令声播放失败（忽略）: %s", e)
