import os
import sys
import math
import random
import time
import threading
import subprocess
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import List, Optional, Tuple, Dict

import ctypes
from ctypes import wintypes

from PyQt6.QtCore import (
    Qt, QTimer, QPoint, QPointF, QRect, QRectF, QSize
)
from PyQt6.QtGui import (
    QPainter, QPainterPath, QColor, QPen, QBrush, QLinearGradient,
    QRadialGradient, QFont, QIcon, QPixmap, QAction,
    QCursor, QRegion
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QMenu, QSystemTrayIcon
)

try:
    import winsound
    HAS_WINSOUND = True
except ImportError:
    HAS_WINSOUND = False


# ==============================================================================
# 0. MASAÜSTÜ KISAYOLU VE İKON OLUŞTURUCU (.EXE VE .PY UYUMLU)
# ==============================================================================

def create_parrot_pixmap(size: int = 128) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = size / 64.0
    p.scale(s, s)

    p.setPen(QPen(QColor("#5A4A2E"), 2.5))
    p.setBrush(QBrush(QColor("#FFE84D")))
    p.drawEllipse(QRectF(12, 16, 40, 40))

    crest = QPainterPath()
    crest.moveTo(28, 16)
    crest.quadTo(18, 2, 12, 6)
    crest.quadTo(22, 10, 34, 16)
    p.setBrush(QBrush(QColor("#FFD61E")))
    p.drawPath(crest)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor("#FF6833")))
    p.drawEllipse(QPointF(28, 38), 7.5, 7.5)

    p.setBrush(QBrush(QColor("#1A1715")))
    p.drawEllipse(QPointF(38, 30), 4.0, 4.0)
    p.setBrush(QBrush(Qt.GlobalColor.white))
    p.drawEllipse(QPointF(36.8, 28.8), 1.5, 1.5)

    p.setPen(QPen(QColor("#5A4A2E"), 2.0))
    p.setBrush(QBrush(QColor("#E9D6BA")))
    beak = QPainterPath()
    beak.moveTo(49, 32)
    beak.quadTo(58, 33, 54, 43)
    beak.quadTo(49, 39, 49, 32)
    p.drawPath(beak)

    p.end()
    return pm


def ensure_desktop_shortcut() -> None:
    if not sys.platform.startswith("win"):
        return

    try:
        is_frozen = getattr(sys, "frozen", False)

        if is_frozen:
            target_path = sys.executable
            work_dir = os.path.dirname(sys.executable)
            arguments = ""
            ico_path = target_path
        else:
            script_path = os.path.abspath(__file__)
            work_dir = os.path.dirname(script_path)
            ico_path = os.path.join(work_dir, "sultan_papagani.ico")

            if not os.path.exists(ico_path):
                pm = create_parrot_pixmap(128)
                pm.save(ico_path, "ICO")

            exe_dir = os.path.dirname(sys.executable)
            pythonw_exe = os.path.join(exe_dir, "pythonw.exe")
            target_path = pythonw_exe if os.path.exists(pythonw_exe) else sys.executable
            arguments = f'"{script_path}"'

        desktop_dir = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(desktop_dir):
            return

        shortcut_path = os.path.join(desktop_dir, "Sarı Sultan Papağanı.lnk")

        ps_script = (
            f'$ws = New-Object -ComObject WScript.Shell; '
            f'$sc = $ws.CreateShortcut("{shortcut_path}"); '
            f'$sc.TargetPath = "{target_path}"; '
            f'$sc.Arguments = \'{arguments}\'; '
            f'$sc.WorkingDirectory = "{work_dir}"; '
            f'$sc.IconLocation = "{ico_path}"; '
            f'$sc.Description = "Sarı Sultan Papağanı Masaüstü Maskotu"; '
            f'$sc.Save()'
        )

        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            creationflags=0x08000000,
            timeout=5,
            check=False
        )
    except Exception:
        pass


# ==============================================================================
# 1. WINDOWS API VE PENCERE TAKİP SİSTEMİ (WindowTracker)
# ==============================================================================

@dataclass
class WindowInfo:
    hwnd: int
    rect: QRect
    title: str


class WindowTracker:
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    DWMWA_CLOAKED = 14
    SPI_GETWORKAREA = 0x0030

    IGNORED_CLASSES = {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow",
        "ApplicationFrameWindow",
        "ForegroundStaging",
        "MultitaskingViewFrame",
    }

    def __init__(self, ignore_hwnd: int = 0):
        self.ignore_hwnd = ignore_hwnd
        self.windows: List[WindowInfo] = []
        self._window_map: Dict[int, WindowInfo] = {}
        self.work_area: QRect = QRect(0, 0, 1920, 1040)

        self.is_windows = sys.platform.startswith("win")
        if self.is_windows:
            self.user32 = ctypes.windll.user32
            try:
                self.dwmapi = ctypes.windll.dwmapi
            except Exception:
                self.dwmapi = None
        else:
            self.user32 = None
            self.dwmapi = None

        self.update_work_area()

    def update_work_area(self) -> QRect:
        if self.is_windows and self.user32:
            rect = wintypes.RECT()
            if self.user32.SystemParametersInfoW(self.SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                self.work_area = QRect(
                    rect.left,
                    rect.top,
                    rect.right - rect.left,
                    rect.bottom - rect.top
                )
                return self.work_area

        screen = QApplication.primaryScreen()
        if screen:
            self.work_area = screen.availableGeometry()
        return self.work_area

    def _get_real_window_rect(self, hwnd: int) -> Optional[QRect]:
        rect = wintypes.RECT()
        got_rect = False

        if self.dwmapi:
            hr = self.dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(hwnd),
                wintypes.DWORD(self.DWMWA_EXTENDED_FRAME_BOUNDS),
                ctypes.byref(rect),
                ctypes.sizeof(rect)
            )
            if hr == 0:
                got_rect = True

        if not got_rect and self.user32:
            if self.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
                got_rect = True

        if not got_rect:
            return None

        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w <= 20 or h <= 20:
            return None

        return QRect(rect.left, rect.top, w, h)

    def _is_window_cloaked(self, hwnd: int) -> bool:
        if not self.dwmapi:
            return False
        cloaked = wintypes.DWORD(0)
        hr = self.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(self.DWMWA_CLOAKED),
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked)
        )
        return hr == 0 and cloaked.value != 0

    def scan_windows(self) -> None:
        self.update_work_area()
        if not self.is_windows or not self.user32:
            self.windows = []
            self._window_map = {}
            return

        collected: List[WindowInfo] = []
        new_map: Dict[int, WindowInfo] = {}

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def enum_callback(hwnd, _lparam):
            try:
                hwnd_val = int(hwnd)
                if hwnd_val == self.ignore_hwnd:
                    return True
                if not self.user32.IsWindowVisible(hwnd):
                    return True
                if self.user32.IsIconic(hwnd):
                    return True
                if self._is_window_cloaked(hwnd_val):
                    return True

                class_buf = ctypes.create_unicode_buffer(256)
                self.user32.GetClassNameW(hwnd, class_buf, 256)
                if class_buf.value in self.IGNORED_CLASSES:
                    return True

                length = self.user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True

                title_buf = ctypes.create_unicode_buffer(length + 1)
                self.user32.GetWindowTextW(hwnd, title_buf, length + 1)
                title = title_buf.value

                ex_style = self.user32.GetWindowLongW(hwnd, -20)
                if (ex_style & 0x00000080) or (ex_style & 0x08000000):
                    return True

                qrect = self._get_real_window_rect(hwnd_val)
                if not qrect:
                    return True

                if (qrect.width() >= self.work_area.width() and
                        qrect.height() >= self.work_area.height() and
                        qrect.top() <= self.work_area.top()):
                    return True

                info = WindowInfo(hwnd=hwnd_val, rect=qrect, title=title)
                collected.append(info)
                new_map[hwnd_val] = info
            except Exception:
                pass
            return True

        try:
            self.user32.EnumWindows(WNDENUMPROC(enum_callback), 0)
        except Exception:
            pass
        self.windows = collected
        self._window_map = new_map

    def get_window_by_hwnd(self, hwnd: int) -> Optional[WindowInfo]:
        return self._window_map.get(hwnd)

    def get_random_perch_target(
        self,
        current_x: float,
        current_y: float,
        current_hwnd: Optional[int],
        margin: float = 22.0
    ) -> Tuple[Optional[int], float, float, float, float]:
        candidates: List[Tuple[Optional[int], float, float, float, float]] = []

        for win in self.windows:
            r = win.rect
            top_y = float(r.top())
            if top_y < self.work_area.top() + 85 or top_y > self.work_area.bottom() - 25:
                continue
            if r.width() < margin * 2 + 45:
                continue

            left_x = float(r.left() + margin)
            right_x = float(r.right() - margin)

            if win.hwnd == current_hwnd and r.width() < 260:
                continue

            for _ in range(3):
                tx = random.uniform(left_x, right_x)
                if math.hypot(tx - current_x, top_y - current_y) < 110.0:
                    continue
                if not self._is_point_occluded(tx, top_y - 4.0, win.hwnd):
                    candidates.append((win.hwnd, tx, top_y, left_x, right_x))
                    break

        tb_y = float(self.work_area.bottom())
        tb_left = float(self.work_area.left() + margin)
        tb_right = float(self.work_area.right() - margin)
        if tb_right > tb_left + 80:
            for _ in range(2):
                tx = random.uniform(tb_left, tb_right)
                if math.hypot(tx - current_x, tb_y - current_y) >= 140.0:
                    candidates.append((None, tx, tb_y, tb_left, tb_right))

        if not candidates:
            fallback_x = tb_left + 60.0 if current_x > self.work_area.center().x() else tb_right - 60.0
            return None, fallback_x, tb_y, tb_left, tb_right

        win_candidates = [c for c in candidates if c[0] is not None]
        if win_candidates and random.random() < 0.72:
            return random.choice(win_candidates)
        return random.choice(candidates)

    def find_landing_surface(
        self,
        foot_x: float,
        prev_foot_y: float,
        curr_foot_y: float,
        margin: float = 14.0
    ) -> Tuple[Optional[int], float, float, float]:
        best_y = float(self.work_area.bottom())
        best_hwnd: Optional[int] = None
        best_left = float(self.work_area.left() + margin)
        best_right = float(self.work_area.right() - margin)

        for win in self.windows:
            r = win.rect
            top_y = float(r.top())
            if top_y < self.work_area.top() + 35:
                continue

            if (r.left() + margin) <= foot_x <= (r.right() - margin):
                if self._is_point_occluded(foot_x, top_y - 2.0, win.hwnd):
                    continue

                if (prev_foot_y - 6.0) <= top_y <= (curr_foot_y + 10.0):
                    if top_y < best_y:
                        best_y = top_y
                        best_hwnd = win.hwnd
                        best_left = float(r.left() + margin)
                        best_right = float(r.right() - margin)

        if best_hwnd is not None:
            return best_hwnd, best_y, best_left, best_right

        taskbar_y = float(self.work_area.bottom())
        if curr_foot_y >= taskbar_y - 2.0:
            return None, taskbar_y, float(self.work_area.left() + margin), float(self.work_area.right() - margin)

        return -1, curr_foot_y, 0.0, 0.0

    def _is_point_occluded(self, x: float, y: float, target_hwnd: int) -> bool:
        pt = QPoint(int(x), int(y))
        for win in self.windows:
            if win.hwnd == target_hwnd:
                return False
            if win.rect.contains(pt):
                return True
        return False


# ==============================================================================
# 2. PARÇACIK VE YERDEKİ NESNELER (TÜY, PİSLİK, ÇEKİRDEK)
# ==============================================================================

class ParticleType(Enum):
    HEART = auto()
    NOTE = auto()
    ZZZ = auto()
    FEATHER = auto()
    SEED_SHELL = auto()
    CLEAN_SPARKLE = auto()


@dataclass
class Particle:
    ptype: ParticleType
    x: float
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    size: float
    rotation: float = 0.0
    vrot: float = 0.0
    text: str = ""
    color: QColor = field(default_factory=lambda: QColor(255, 105, 180))
    phase: float = field(default_factory=lambda: random.uniform(0, math.tau))

    def update(self, dt: float) -> bool:
        self.life -= dt
        if self.life <= 0:
            return False

        self.x += self.vx * dt
        self.y += self.vy * dt
        self.rotation += self.vrot * dt
        self.phase += dt * 4.5

        if self.ptype in (ParticleType.HEART, ParticleType.NOTE, ParticleType.ZZZ):
            self.x += math.sin(self.phase) * 14.0 * dt
        elif self.ptype == ParticleType.FEATHER:
            self.x += math.sin(self.phase * 0.7) * 28.0 * dt
            self.vy = min(self.vy + 18.0 * dt, 35.0)
        elif self.ptype == ParticleType.SEED_SHELL:
            self.vy += 380.0 * dt

        return True

    def draw(self, painter: QPainter) -> None:
        alpha_ratio = max(0.0, min(1.0, self.life / max(0.001, self.max_life)))
        alpha = int(255 * (alpha_ratio ** 0.75))

        painter.save()
        painter.translate(self.x, self.y)
        painter.rotate(self.rotation)

        col = QColor(self.color)
        col.setAlpha(alpha)

        if self.ptype == ParticleType.HEART:
            s = self.size * (0.8 + 0.25 * math.sin((1.0 - alpha_ratio) * math.pi))
            path = QPainterPath()
            path.moveTo(0, s * 0.3)
            path.cubicTo(-s * 0.6, -s * 0.35, -s * 1.1, s * 0.25, 0, s * 0.95)
            path.cubicTo(s * 1.1, s * 0.25, s * 0.6, -s * 0.35, 0, s * 0.3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(col))
            painter.drawPath(path)

        elif self.ptype in (ParticleType.NOTE, ParticleType.ZZZ):
            font = QFont("Segoe UI Symbol", max(8, int(self.size)), QFont.Weight.Bold)
            painter.setFont(font)
            painter.setPen(QColor(40, 30, 20, int(alpha * 0.5)))
            painter.drawText(QPointF(1, 1), self.text)
            painter.setPen(col)
            painter.drawText(QPointF(0, 0), self.text)

        elif self.ptype == ParticleType.FEATHER:
            s = self.size
            path = QPainterPath()
            path.moveTo(-s, 0)
            path.quadTo(0, -s * 0.45, s, 0)
            path.quadTo(0, s * 0.45, -s, 0)
            painter.setPen(QPen(QColor(220, 180, 40, alpha), 1.0))
            painter.setBrush(QBrush(col))
            painter.drawPath(path)

        elif self.ptype == ParticleType.SEED_SHELL:
            s = self.size
            painter.setPen(QPen(QColor(40, 40, 40, alpha), 1.0))
            painter.setBrush(QBrush(col))
            painter.drawEllipse(QRectF(-s * 0.6, -s * 0.3, s * 1.2, s * 0.6))

        elif self.ptype == ParticleType.CLEAN_SPARKLE:
            s = self.size * alpha_ratio
            painter.setPen(QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(-s, 0), QPointF(s, 0))
            painter.drawLine(QPointF(0, -s), QPointF(0, s))

        painter.restore()


@dataclass
class SunflowerSeed:
    x: float
    y: float
    vy: float = 0.0
    landed: bool = False
    bites_left: int = 3

    def update(self, dt: float, ground_y: float) -> None:
        if not self.landed:
            self.vy += 680.0 * dt
            self.y += self.vy * dt
            if self.y >= ground_y - 3.5:
                self.y = ground_y - 3.5
                self.vy = 0.0
                self.landed = True
        else:
            self.y = ground_y - 3.5

    def draw_at(self, painter: QPainter, local_x: float, local_y: float, scale: float) -> None:
        painter.save()
        painter.translate(local_x, local_y)
        painter.scale(scale, scale)
        painter.rotate(-16.0)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, 55)))
        painter.drawEllipse(QRectF(-7.5, 1.5, 15.0, 4.0))

        grad = QLinearGradient(-7, -4, 7, 4)
        grad.setColorAt(0.0, QColor("#3A3A3C"))
        grad.setColorAt(0.5, QColor("#636368"))
        grad.setColorAt(1.0, QColor("#252528"))

        painter.setPen(QPen(QColor("#1E1E20"), 1.2))
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(QRectF(-8.0, -4.5, 16.0, 9.0))

        painter.setPen(QPen(QColor("#F2F2F2"), 1.15, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(-5.5, -1.6), QPointF(5.5, -1.6))
        painter.drawLine(QPointF(-6.0, 0.4), QPointF(6.0, 0.4))
        painter.drawLine(QPointF(-4.2, 2.3), QPointF(4.2, 2.3))

        painter.restore()


class LitterType(Enum):
    DROPPED_FEATHER = auto()
    DROPPING = auto()


@dataclass
class LitterItem:
    ltype: LitterType
    x: float
    y: float
    vy: float = 0.0
    landed: bool = False
    rotation: float = field(default_factory=lambda: random.uniform(-25.0, 25.0))
    clean_progress: float = 0.0
    perched_hwnd: Optional[int] = None
    phase: float = field(default_factory=lambda: random.uniform(0, math.tau))

    def update(self, dt: float, ground_y: float, is_holding: bool) -> bool:
        self.phase += dt * 3.0
        if not self.landed:
            self.vy += 420.0 * dt
            self.y += self.vy * dt
            if self.ltype == LitterType.DROPPED_FEATHER:
                self.x += math.sin(self.phase * 2.0) * 14.0 * dt
            if self.y >= ground_y - 2.0:
                self.y = ground_y - 2.0
                self.vy = 0.0
                self.landed = True
        else:
            self.y = ground_y - 2.0

        if is_holding:
            self.clean_progress += dt * 1.35
            if self.clean_progress >= 1.0:
                return False
        else:
            self.clean_progress = max(0.0, self.clean_progress - dt * 0.6)

        return True

    def draw_at(self, painter: QPainter, local_x: float, local_y: float, scale: float) -> None:
        remain = max(0.05, 1.0 - self.clean_progress)
        alpha = int(255 * remain)

        painter.save()
        painter.translate(local_x, local_y)
        painter.scale(scale * (0.7 + 0.3 * remain), scale * (0.7 + 0.3 * remain))

        if self.ltype == LitterType.DROPPED_FEATHER:
            painter.save()
            painter.rotate(self.rotation)
            path = QPainterPath()
            path.moveTo(-10.0, 0.0)
            path.quadTo(0.0, -5.0, 10.0, -1.0)
            path.quadTo(0.0, 4.5, -10.0, 0.0)
            painter.setPen(QPen(QColor(170, 135, 30, alpha), 1.1))
            painter.setBrush(QBrush(QColor(255, 232, 85, alpha)))
            painter.drawPath(path)

            painter.setPen(QPen(QColor(245, 240, 210, alpha), 1.0))
            painter.drawLine(QPointF(-12.0, 0.5), QPointF(8.0, -0.5))
            painter.restore()

        elif self.ltype == LitterType.DROPPING:
            painter.setPen(QPen(QColor(90, 95, 85, alpha), 1.1))
            painter.setBrush(QBrush(QColor(248, 250, 245, alpha)))
            painter.drawEllipse(QRectF(-8.5, -3.5, 17.0, 6.0))

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(115, 138, 95, alpha)))
            painter.drawEllipse(QRectF(-4.2, -2.5, 8.4, 4.0))

            painter.setBrush(QBrush(QColor(255, 255, 255, alpha)))
            painter.drawEllipse(QRectF(-2.2, -4.5, 4.4, 3.0))

            wave = math.sin(self.phase) * 2.0
            stink_pen = QPen(QColor(135, 165, 105, int(alpha * 0.65)), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(stink_pen)
            painter.drawLine(QPointF(-3.0 + wave * 0.5, -7.0), QPointF(-3.0 - wave * 0.5, -13.0))
            painter.drawLine(QPointF(3.0 - wave * 0.5, -8.0), QPointF(3.0 + wave * 0.5, -14.0))

        if self.clean_progress > 0.02:
            ring_r = 16.0
            painter.setPen(QPen(QColor(255, 255, 255, 190), 3.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0, -3.0), ring_r, ring_r)

            prog_pen = QPen(QColor("#38B000"), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(prog_pen)
            span_angle = int(-self.clean_progress * 360 * 16)
            painter.drawArc(QRectF(-ring_r, -3.0 - ring_r, ring_r * 2, ring_r * 2), 90 * 16, span_angle)

        painter.restore()


# ==============================================================================
# 3. DURUM MAKİNESİ VE ANİMASYON PARAMETRELERİ
# ==============================================================================

class CockatielState(Enum):
    IDLE = auto()
    WALKING = auto()
    SCRATCHING = auto()
    PREENING = auto()
    SINGING = auto()
    SLEEPING = auto()
    DRAGGED = auto()
    FALLING = auto()
    EATING = auto()
    FLYING = auto()


@dataclass
class PoseParameters:
    facing_right: bool = True
    crest_angle_deg: float = 48.0
    head_tilt_deg: float = 0.0
    head_bob_y: float = 0.0
    head_turn_back: float = 0.0
    beak_open: float = 0.0
    eye_openness: float = 1.0
    eye_look_x: float = 0.0
    eye_look_y: float = 0.0
    body_puff: float = 1.0
    breath_scale: float = 1.0
    squash_x: float = 1.0
    squash_y: float = 1.0
    wing_spread: float = 0.0
    wing_flap_angle: float = 0.0
    tail_wag_deg: float = 0.0
    left_foot_offset: QPointF = field(default_factory=QPointF)
    right_foot_offset: QPointF = field(default_factory=QPointF)
    scratch_foot_up: float = 0.0
    cheek_glow: float = 1.0
    body_pitch_deg: float = 0.0


# ==============================================================================
# 4. PROSEDÜREL LUTINO SULTAN PAPAĞANI ÇİZİCİSİ
# ==============================================================================

class CockatielRenderer:
    def __init__(self):
        self.col_body_light = QColor("#FFFDF2")
        self.col_body_mid = QColor("#FFF5C0")
        self.col_body_shadow = QColor("#EFE094")
        self.col_head_bright = QColor("#FFE84D")
        self.col_head_top = QColor("#FFD61E")
        self.col_crest_tip = QColor("#FFCC00")
        self.col_wing_main = QColor("#FFF2AE")
        self.col_wing_edge = QColor("#F2CF5B")
        self.col_wing_feather = QColor("#E5BC42")
        self.col_cheek = QColor("#FF6833")
        self.col_cheek_inner = QColor("#FF8454")
        self.col_beak_upper = QColor("#E9D6BA")
        self.col_beak_lower = QColor("#D5C0A2")
        self.col_beak_dark = QColor("#B49E80")
        self.col_foot = QColor("#D9A8A8")
        self.col_foot_shadow = QColor("#B88484")
        self.col_outline = QColor("#5A4A2E")

    def get_hitbox_local(self, scale: float) -> QRectF:
        w = 88.0 * scale
        h = 118.0 * scale
        return QRectF(-w * 0.52, -h, w, h)

    def render(self, painter: QPainter, origin: QPointF, scale: float, pose: PoseParameters) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        painter.translate(origin)
        dir_sign = 1.0 if pose.facing_right else -1.0
        painter.scale(scale * dir_sign, scale)

        self._draw_ground_shadow(painter, pose)

        painter.save()
        if abs(pose.body_pitch_deg) > 0.1:
            painter.translate(0.0, -35.0)
            painter.rotate(pose.body_pitch_deg)
            painter.translate(0.0, 35.0)

        self._draw_foot(painter, base_x=-5.0, offset=pose.left_foot_offset, is_back=True)

        painter.save()
        painter.scale(pose.squash_x * pose.breath_scale, pose.squash_y)

        self._draw_tail(painter, pose)
        if pose.wing_spread > 0.05:
            self._draw_wing(painter, pose, is_front=False)

        self._draw_body(painter, pose)
        self._draw_wing(painter, pose, is_front=True)
        self._draw_head_assembly(painter, pose)

        painter.restore()

        if pose.scratch_foot_up > 0.01:
            self._draw_scratching_foot(painter, pose)
        else:
            self._draw_foot(painter, base_x=6.0, offset=pose.right_foot_offset, is_back=False)

        painter.restore()
        painter.restore()

    def _draw_ground_shadow(self, painter: QPainter, pose: PoseParameters) -> None:
        if pose.wing_spread > 0.35:
            return
        painter.save()
        shadow_w = 34.0 * pose.body_puff * pose.squash_x
        grad = QRadialGradient(0, 0, shadow_w * 0.6)
        grad.setColorAt(0.0, QColor(20, 15, 10, 75))
        grad.setColorAt(1.0, QColor(20, 15, 10, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(QRectF(-shadow_w * 0.55, -3.5, shadow_w * 1.1, 7.0))
        painter.restore()

    def _draw_tail(self, painter: QPainter, pose: PoseParameters) -> None:
        painter.save()
        painter.translate(-14.0, -24.0)
        painter.rotate(pose.tail_wag_deg)

        main_tail = QPainterPath()
        main_tail.moveTo(0, -4)
        main_tail.quadTo(-26, 16, -48, 34)
        main_tail.quadTo(-44, 38, -36, 33)
        main_tail.quadTo(-16, 18, 4, 4)
        main_tail.closeSubpath()

        sub_tail = QPainterPath()
        sub_tail.moveTo(-2, -2)
        sub_tail.quadTo(-22, 11, -37, 23)
        sub_tail.quadTo(-32, 26, -24, 21)
        sub_tail.quadTo(-10, 12, 2, 2)
        sub_tail.closeSubpath()

        grad = QLinearGradient(0, 0, -46, 34)
        grad.setColorAt(0.0, self.col_body_mid)
        grad.setColorAt(0.65, self.col_head_bright)
        grad.setColorAt(1.0, QColor("#FFF9D6"))

        painter.setPen(QPen(self.col_outline, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QBrush(self.col_wing_edge))
        painter.drawPath(sub_tail)
        painter.setBrush(QBrush(grad))
        painter.drawPath(main_tail)
        painter.restore()

    def _draw_body(self, painter: QPainter, pose: PoseParameters) -> None:
        painter.save()
        puff = pose.body_puff

        body_path = QPainterPath()
        top_y = -66.0 + (puff - 1.0) * 14.0
        bot_y = -9.0
        front_x = 21.0 * puff
        back_x = -23.0 * puff

        body_path.moveTo(0, top_y)
        body_path.cubicTo(
            front_x * 0.85, top_y + 4.0,
            front_x * 1.15, -36.0,
            front_x * 0.65, bot_y - 3.0
        )
        body_path.quadTo(0, bot_y + 4.0, back_x * 0.65, bot_y - 3.0)
        body_path.cubicTo(
            back_x * 1.15, -34.0,
            back_x * 0.85, top_y + 4.0,
            0, top_y
        )
        body_path.closeSubpath()

        grad = QRadialGradient(6.0, -40.0, 42.0 * puff)
        grad.setColorAt(0.0, self.col_body_light)
        grad.setColorAt(0.65, self.col_body_mid)
        grad.setColorAt(1.0, self.col_body_shadow)

        painter.setPen(QPen(self.col_outline, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QBrush(grad))
        painter.drawPath(body_path)

        if puff > 1.08:
            painter.setPen(QPen(QColor(215, 195, 120, 140), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(QRectF(-6, -34, 12, 8), 200 * 16, 140 * 16)
            painter.drawArc(QRectF(2, -26, 10, 7), 200 * 16, 140 * 16)

        painter.restore()

    def _draw_wing(self, painter: QPainter, pose: PoseParameters, is_front: bool) -> None:
        painter.save()
        spread = pose.wing_spread
        flap = pose.wing_flap_angle

        if is_front:
            painter.translate(-4.0, -54.0)
            angle = -8.0 - spread * (48.0 + flap)
        else:
            painter.translate(6.0, -56.0)
            angle = -25.0 - spread * (68.0 - flap * 0.8)

        painter.rotate(angle)

        wing_len = 44.0 + spread * 14.0
        wing_w = 16.0 + spread * 7.0

        wing_path = QPainterPath()
        wing_path.moveTo(0, 0)
        wing_path.cubicTo(
            wing_w * 0.85, wing_len * 0.15,
            wing_w * 0.75, wing_len * 0.65,
            -wing_w * 0.55, wing_len
        )
        wing_path.cubicTo(
            -wing_w * 1.15, wing_len * 0.68,
            -wing_w * 0.95, wing_len * 0.2,
            0, 0
        )
        wing_path.closeSubpath()

        grad = QLinearGradient(0, 0, -wing_w * 0.4, wing_len)
        grad.setColorAt(0.0, self.col_body_mid)
        grad.setColorAt(0.55, self.col_wing_main)
        grad.setColorAt(1.0, self.col_wing_edge)

        painter.setPen(QPen(self.col_outline, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QBrush(grad))
        painter.drawPath(wing_path)

        painter.setPen(QPen(self.col_wing_feather, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(-2.0, wing_len * 0.35), QPointF(-wing_w * 0.52, wing_len * 0.62))
        painter.drawLine(QPointF(1.0, wing_len * 0.48), QPointF(-wing_w * 0.48, wing_len * 0.78))
        if spread > 0.2:
            painter.drawLine(QPointF(3.0, wing_len * 0.58), QPointF(-wing_w * 0.35, wing_len * 0.90))

        painter.restore()

    def _draw_head_assembly(self, painter: QPainter, pose: PoseParameters) -> None:
        painter.save()
        head_y = -68.0 + pose.head_bob_y + (pose.body_puff - 1.0) * 14.0
        head_x = 3.0 - pose.head_turn_back * 9.0

        painter.translate(head_x, head_y)
        painter.rotate(pose.head_tilt_deg)

        self._draw_crest(painter, pose)

        head_path = QPainterPath()
        head_path.moveTo(-14.0, 6.0)
        head_path.cubicTo(-17.0, -8.0, -11.0, -21.0, 2.0, -21.0)
        head_path.cubicTo(14.5, -21.0, 19.5, -10.0, 17.0, 2.0)
        head_path.cubicTo(15.0, 10.0, -10.0, 11.0, -14.0, 6.0)
        head_path.closeSubpath()

        head_grad = QRadialGradient(4.0, -8.0, 23.0)
        head_grad.setColorAt(0.0, self.col_head_bright)
        head_grad.setColorAt(0.75, self.col_head_top)
        head_grad.setColorAt(1.0, QColor("#F2C41D"))

        painter.setPen(QPen(self.col_outline, 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QBrush(head_grad))
        painter.drawPath(head_path)

        if pose.head_turn_back > 0.65:
            self._draw_eye(painter, pose, x_offset=-2.0)
            painter.restore()
            return

        self._draw_cheek(painter, pose)
        self._draw_beak(painter, pose)
        self._draw_eye(painter, pose, x_offset=0.0)

        painter.restore()

    def _draw_crest(self, painter: QPainter, pose: PoseParameters) -> None:
        painter.save()
        painter.translate(2.0, -19.5)
        base_rot = -(90.0 - pose.crest_angle_deg)
        painter.rotate(base_rot)

        feathers = [
            (28.0, 3.6, 4.0, -10.0),
            (24.0, 3.2, -7.0, -12.0),
            (19.0, 2.8, -17.0, -13.0),
            (14.0, 2.4, -27.0, -12.0),
        ]

        for length, width, angle_off, curl in feathers:
            painter.save()
            painter.rotate(angle_off)

            fpath = QPainterPath()
            fpath.moveTo(-width * 0.5, 2.0)
            fpath.quadTo(curl * 0.5 - width * 0.3, -length * 0.55, curl, -length)
            fpath.quadTo(curl * 0.4 + width * 0.4, -length * 0.52, width * 0.5, 2.0)
            fpath.closeSubpath()

            fgrad = QLinearGradient(0, 0, curl, -length)
            fgrad.setColorAt(0.0, self.col_head_top)
            fgrad.setColorAt(1.0, self.col_crest_tip)

            painter.setPen(QPen(self.col_outline, 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(QBrush(fgrad))
            painter.drawPath(fpath)
            painter.restore()

        painter.restore()

    def _draw_cheek(self, painter: QPainter, pose: PoseParameters) -> None:
        painter.save()
        cheek_center = QPointF(2.5, -1.5)
        r = 6.2

        grad = QRadialGradient(cheek_center, r)
        c1 = QColor(self.col_cheek_inner)
        c2 = QColor(self.col_cheek)
        if pose.cheek_glow > 1.0:
            c1 = c1.lighter(110)
        grad.setColorAt(0.0, c1)
        grad.setColorAt(0.85, c2)
        grad.setColorAt(1.0, QColor(255, 104, 51, 180))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(cheek_center, r, r * 0.92)
        painter.restore()

    def _draw_beak(self, painter: QPainter, pose: PoseParameters) -> None:
        painter.save()
        painter.translate(15.5, -4.5)

        painter.save()
        painter.translate(0.0, 2.2)
        painter.rotate(pose.beak_open * 28.0)

        lower_beak = QPainterPath()
        lower_beak.moveTo(-1.0, -1.5)
        lower_beak.quadTo(6.5, -1.0, 7.5, 2.5)
        lower_beak.quadTo(3.0, 5.2, -1.5, 3.2)
        lower_beak.closeSubpath()

        painter.setPen(QPen(self.col_outline, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QBrush(self.col_beak_lower))
        painter.drawPath(lower_beak)

        if pose.beak_open > 0.25:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#E87A88")))
            painter.drawEllipse(QRectF(0.5, -0.5, 4.2, 2.4))

        painter.restore()

        upper_beak = QPainterPath()
        upper_beak.moveTo(-1.5, -4.0)
        upper_beak.cubicTo(6.5, -5.0, 11.5, -0.5, 9.5, 6.2)
        upper_beak.quadTo(6.5, 3.0, 2.5, 2.5)
        upper_beak.quadTo(-1.0, 2.0, -1.5, -4.0)
        upper_beak.closeSubpath()

        bgrad = QLinearGradient(0, -4, 9, 5)
        bgrad.setColorAt(0.0, self.col_beak_upper)
        bgrad.setColorAt(1.0, self.col_beak_dark)

        painter.setPen(QPen(self.col_outline, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QBrush(bgrad))
        painter.drawPath(upper_beak)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#B89F82")))
        painter.drawEllipse(QPointF(1.2, -2.2), 1.0, 0.8)

        painter.restore()

    def _draw_eye(self, painter: QPainter, pose: PoseParameters, x_offset: float = 0.0) -> None:
        painter.save()
        eye_pos = QPointF(7.5 + x_offset, -9.5)
        painter.translate(eye_pos)

        openness = pose.eye_openness

        if openness <= 0.15:
            pen = QPen(self.col_outline, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(QRectF(-4.2, -2.5, 8.4, 5.5), 195 * 16, 150 * 16)
            painter.restore()
            return

        if openness <= 0.42:
            pen = QPen(self.col_outline, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(QRectF(-4.2, -2.0, 8.4, 5.5), 15 * 16, 150 * 16)
            painter.restore()
            return

        r = 3.8 * min(1.25, max(0.85, openness))
        painter.setPen(QPen(QColor("#221C14"), 1.0))
        painter.setBrush(QBrush(QColor("#1A1715")))
        painter.drawEllipse(QPointF(0, 0), r, r)

        lx = pose.eye_look_x * 1.1
        ly = pose.eye_look_y * 1.1
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255, 245)))
        painter.drawEllipse(QPointF(-1.1 + lx, -1.2 + ly), r * 0.36, r * 0.36)
        painter.drawEllipse(QPointF(1.1 + lx, 1.0 + ly), r * 0.18, r * 0.18)

        if openness < 0.95:
            lid_h = r * 2.0 * (1.0 - openness)
            painter.setBrush(QBrush(self.col_head_top))
            painter.setPen(QPen(self.col_outline, 1.1))
            painter.drawRect(QRectF(-r - 0.5, -r - 0.5, (r + 0.5) * 2, lid_h))

        painter.restore()

    def _draw_foot(self, painter: QPainter, base_x: float, offset: QPointF, is_back: bool) -> None:
        painter.save()
        fx = base_x + offset.x()
        fy = offset.y()

        col = self.col_foot_shadow if is_back else self.col_foot
        pen = QPen(col, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        outline_pen = QPen(self.col_outline, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)

        ankle = QPointF(fx, fy - 2.0)
        hip = QPointF(base_x * 0.7, -11.0)
        painter.setPen(outline_pen)
        painter.drawLine(hip, ankle)
        painter.setPen(pen)
        painter.drawLine(hip, ankle)

        toes = [
            (ankle, QPointF(fx + 6.5, fy)),
            (ankle, QPointF(fx + 4.5, fy + 1.0)),
            (ankle, QPointF(fx - 5.0, fy)),
        ]
        for p1, p2 in toes:
            painter.setPen(QPen(self.col_outline, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(p1, p2)
            painter.setPen(QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(p1, p2)

        painter.restore()

    def _draw_scratching_foot(self, painter: QPainter, pose: PoseParameters) -> None:
        painter.save()
        t = pose.scratch_foot_up
        target_x = 1.0 + math.sin(t * 28.0) * 2.2
        target_y = -62.0 + math.cos(t * 28.0) * 2.5

        hip = QPointF(4.0, -16.0)
        foot_pt = QPointF(
            hip.x() + (target_x - hip.x()) * min(1.0, t * 1.4),
            hip.y() + (target_y - hip.y()) * min(1.0, t * 1.4)
        )

        painter.setPen(QPen(self.col_outline, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(hip, foot_pt)
        painter.setPen(QPen(self.col_foot, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(hip, foot_pt)

        for dx, dy in [(3.5, -2.5), (4.5, 0.5), (2.5, 2.8)]:
            p2 = QPointF(foot_pt.x() + dx, foot_pt.y() + dy)
            painter.setPen(QPen(self.col_outline, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(foot_pt, p2)
            painter.setPen(QPen(self.col_foot, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(foot_pt, p2)

        painter.restore()


# ==============================================================================
# 5. BAĞIMSIZ MİNİ PENCERE YÖNETİCİSİ (HAYALET İZ / DWM GHOSTING ÖNLEYİCİ)
# ==============================================================================

class MiniPropWidget(QWidget):
    """
    Tam ekran pencere + setMask() yerine her çekirdek, tüy veya pislik için
    kendi boyutunda (48x48) bağımsız şeffaf mini pencere kullanır.
    Bu sayede Windows DWM compositor eski karelerin izini bırakmaz (hayalet iz oluşmaz).
    """
    def __init__(self, mascot: "DesktopMascot", target_ref: object):
        super().__init__()
        self.mascot = mascot
        self.target_ref = target_ref
        self.is_holding = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(48, 48)

    def sync_pos(self, world_x: float, world_y: float) -> None:
        self.move(int(round(world_x - 24)), int(round(world_y - 24)))
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Önceki kare piksellerini tamamen temizle
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        scale = self.mascot.scale_factor
        if isinstance(self.target_ref, SunflowerSeed):
            self.target_ref.draw_at(painter, 24.0, 24.0, scale)
        elif isinstance(self.target_ref, LitterItem):
            self.target_ref.draw_at(painter, 24.0, 24.0, scale)

        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and isinstance(self.target_ref, LitterItem):
            self.is_holding = True
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_holding = False
            event.accept()


# ==============================================================================
# 6. ANA MASAÜSTÜ MASKOTU PENCERESİ (DesktopMascot)
# ==============================================================================

class DesktopMascot(QWidget):
    MAX_FEATHERS = 4
    MAX_DROPPINGS = 3

    def __init__(self):
        super().__init__()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self.scale_factor: float = 1.0
        self.canvas_size = QSize(240, 240)
        self.resize(self.canvas_size)

        self.renderer = CockatielRenderer()
        self.tracker = WindowTracker(ignore_hwnd=int(self.winId()))

        work = self.tracker.work_area
        self.foot_pos = QPointF(float(work.center().x()), float(work.bottom()))
        self.vel = QPointF(0.0, 0.0)
        self.gravity = 1150.0
        self.terminal_vel_y = 320.0

        self.grounded: bool = True
        self.perched_hwnd: Optional[int] = None
        self.last_perched_rect: Optional[QRect] = None
        self.surface_left_x: float = float(work.left() + 20)
        self.surface_right_x: float = float(work.right() - 20)

        self.state = CockatielState.IDLE
        self.state_timer: float = 3.0
        self.walk_dir: int = 1
        self.facing_right: bool = True
        self.anim_time: float = 0.0
        self.idle_elapsed: float = 0.0

        self.fly_start = QPointF(0.0, 0.0)
        self.fly_target = QPointF(0.0, 0.0)
        self.fly_target_hwnd: Optional[int] = None
        self.fly_target_bounds: Tuple[float, float] = (20.0, 1900.0)
        self.fly_progress: float = 0.0
        self.fly_duration: float = 1.2
        self.fly_arc_height: float = 90.0
        self.next_flight_timer: float = random.uniform(35.0, 65.0)

        self.blink_timer: float = 2.5
        self.is_blinking: bool = False
        self.land_squash_timer: float = 0.0

        self.sound_enabled: bool = True
        self.is_chirping_audio: bool = False
        self.particles: List[Particle] = []

        self.active_seed: Optional[SunflowerSeed] = None
        self.seed_widget: Optional[MiniPropWidget] = None

        self.litter_items: List[LitterItem] = []
        self.litter_widgets: Dict[int, MiniPropWidget] = {}

        self.particle_spawn_accum: float = 0.0
        self.preened_feather_dropped: bool = False
        self.last_feather_time: float = time.perf_counter()
        self.last_poop_time: float = time.perf_counter()
        self.shed_timer: float = random.uniform(25.0, 42.0)
        self.poop_timer: float = random.uniform(45.0, 70.0)

        self.is_dragging: bool = False
        self.drag_offset = QPointF(0.0, 0.0)
        self.drag_history: List[Tuple[float, QPointF]] = []
        self.last_hover_pos: Optional[QPointF] = None
        self.pet_rub_accumulator: float = 0.0
        self.is_being_petted: bool = False
        self.pet_cooldown: float = 0.0

        self.pose = PoseParameters()
        self._active_menu: Optional[QMenu] = None

        self._sync_widget_position()
        self._setup_tray_icon()

        self.last_frame_time = time.perf_counter()
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._on_frame_tick)
        self.anim_timer.start(16)

        self.scan_timer = QTimer(self)
        self.scan_timer.timeout.connect(self._on_window_scan_tick)
        self.scan_timer.start(55)
        self._on_window_scan_tick()

    def _setup_tray_icon(self) -> None:
        icon = QIcon(create_parrot_pixmap(64))
        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip("Sarı Sultan Papağanı (Lutino Maskot)")
        self.tray_icon.setContextMenu(self._build_context_menu())
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.call_to_center()

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #FFFDF5;
                color: #3B301E;
                border: 2px solid #E6C85C;
                border-radius: 8px;
                padding: 5px;
                font-family: 'Segoe UI';
                font-size: 10pt;
            }
            QMenu::item {
                padding: 6px 20px;
                border-radius: 5px;
            }
            QMenu::item:selected {
                background-color: #FFE875;
                color: #241D11;
            }
            QMenu::separator {
                height: 1px;
                background: #EAD78C;
                margin: 4px 10px;
            }
        """)

        act_fly = QAction("Konulabilir Bir Yere Uç 🕊️", menu)
        act_fly.triggered.connect(lambda: QTimer.singleShot(10, self.start_random_flight))
        menu.addAction(act_fly)

        act_groom = QAction("Kaşın / Tüy Düzenle", menu)
        act_groom.triggered.connect(lambda: QTimer.singleShot(10, self.trigger_grooming))
        menu.addAction(act_groom)

        act_sing = QAction("Şarkı Söyle / Islık Çal", menu)
        act_sing.triggered.connect(lambda: QTimer.singleShot(10, self.trigger_singing))
        menu.addAction(act_sing)

        act_seed = QAction("Yem / Çekirdek Ver 🌻", menu)
        act_seed.triggered.connect(lambda: QTimer.singleShot(10, self.give_sunflower_seed))
        menu.addAction(act_seed)

        sleep_label = "Uyandır" if self.state == CockatielState.SLEEPING else "Uyu"
        act_sleep = QAction(sleep_label, menu)
        act_sleep.triggered.connect(lambda: QTimer.singleShot(10, self.toggle_sleep))
        menu.addAction(act_sleep)

        menu.addSeparator()

        act_clean = QAction("Tüm Tüyleri & Pislikleri Temizle ✨", menu)
        act_clean.triggered.connect(lambda: QTimer.singleShot(10, self.clean_all_litter))
        menu.addAction(act_clean)

        menu.addSeparator()

        size_menu = menu.addMenu("Boyut")
        for label, sc in [("Küçük (%75)", 0.75), ("Normal (%100)", 1.0), ("Büyük (%140)", 1.4)]:
            act_sz = QAction(label, size_menu)
            act_sz.setCheckable(True)
            act_sz.setChecked(abs(self.scale_factor - sc) < 0.05)
            act_sz.triggered.connect(lambda _chk=False, s=sc: QTimer.singleShot(10, lambda: self.set_mascot_scale(s)))
            size_menu.addAction(act_sz)

        sound_text = f"Ses Efektleri ({'Açık' if self.sound_enabled else 'Kapalı'})"
        act_sound = QAction(sound_text, menu)
        act_sound.triggered.connect(lambda: QTimer.singleShot(10, self.toggle_sound))
        menu.addAction(act_sound)

        act_center = QAction("Kuşu Ortaya Çağır", menu)
        act_center.triggered.connect(lambda: QTimer.singleShot(10, self.call_to_center))
        menu.addAction(act_center)

        menu.addSeparator()

        act_exit = QAction("Çıkış", menu)
        act_exit.triggered.connect(self.quit_application)
        menu.addAction(act_exit)

        return menu

    def _clear_active_seed(self) -> None:
        self.active_seed = None
        if self.seed_widget is not None:
            self.seed_widget.hide()
            self.seed_widget.deleteLater()
            self.seed_widget = None

    def start_random_flight(self) -> None:
        if self.is_dragging or self.state == CockatielState.EATING:
            return

        self.tracker.scan_windows()
        hwnd, tx, ty, left_x, right_x = self.tracker.get_random_perch_target(
            self.foot_pos.x(),
            self.foot_pos.y(),
            self.perched_hwnd,
            margin=20.0 * self.scale_factor
        )

        self.fly_start = QPointF(self.foot_pos.x(), self.foot_pos.y())
        self.fly_target = QPointF(tx, ty)
        self.fly_target_hwnd = hwnd
        self.fly_target_bounds = (left_x, right_x)

        dist = math.hypot(tx - self.fly_start.x(), ty - self.fly_start.y())
        self.fly_duration = max(0.85, min(2.4, dist / 380.0))
        self.fly_arc_height = max(55.0, min(165.0, dist * 0.24 + 45.0))
        self.fly_progress = 0.0

        self.grounded = False
        self.perched_hwnd = None
        self.last_perched_rect = None
        self.vel = QPointF(0.0, 0.0)
        self.facing_right = (tx >= self.fly_start.x())
        self.next_flight_timer = random.uniform(35.0, 65.0)
        self._change_state(CockatielState.FLYING, self.fly_duration + 0.5)

    def trigger_grooming(self) -> None:
        if self.is_dragging:
            return
        self.idle_elapsed = 0.0
        if not self.grounded and self.state != CockatielState.FLYING:
            self.grounded = True
        choice = random.choice([CockatielState.SCRATCHING, CockatielState.PREENING])
        self._change_state(choice, duration=random.uniform(3.2, 4.8))

    def trigger_singing(self) -> None:
        if self.is_dragging:
            return
        self.idle_elapsed = 0.0
        self._change_state(CockatielState.SINGING, duration=random.uniform(3.2, 4.5))
        self.play_cockatiel_whistle()

    def give_sunflower_seed(self) -> None:
        if self.is_dragging:
            return
        self.idle_elapsed = 0.0

        # Önceki çekirdeği ve penceresini tamamen yok et (tek çekirdek garantisi)
        self._clear_active_seed()
        self.particles = [p for p in self.particles if p.ptype != ParticleType.SEED_SHELL]

        if not self.grounded:
            work = self.tracker.update_work_area()
            self.foot_pos = QPointF(
                max(float(work.left() + 45), min(float(work.right() - 45), self.foot_pos.x())),
                float(work.bottom())
            )
            self.vel = QPointF(0.0, 0.0)
            self.grounded = True
            self.perched_hwnd = None
            self.last_perched_rect = None
            self.surface_left_x = float(work.left() + 20)
            self.surface_right_x = float(work.right() - 20)

        dist = 52.0 * self.scale_factor
        dir_sign = 1.0 if self.facing_right else -1.0
        seed_x = self.foot_pos.x() + dir_sign * dist

        if seed_x < self.surface_left_x + 15.0 or seed_x > self.surface_right_x - 15.0:
            dir_sign = -dir_sign
            self.facing_right = (dir_sign > 0)
            seed_x = max(
                self.surface_left_x + 15.0,
                min(self.surface_right_x - 15.0, self.foot_pos.x() + dir_sign * dist)
            )

        self.active_seed = SunflowerSeed(
            x=float(seed_x),
            y=float(self.foot_pos.y() - 48.0),
            vy=0.0,
            landed=False,
            bites_left=3
        )
        self.seed_widget = MiniPropWidget(self, self.active_seed)
        self.seed_widget.sync_pos(self.active_seed.x, self.active_seed.y)

        self.particle_spawn_accum = 0.0
        self._change_state(CockatielState.EATING, duration=12.0)

    def clean_all_litter(self) -> None:
        for item in self.litter_items:
            self._spawn_clean_sparkles(item.x, item.y)
        self.litter_items.clear()
        for wid in list(self.litter_widgets.values()):
            wid.hide()
            wid.deleteLater()
        self.litter_widgets.clear()

    def toggle_sleep(self) -> None:
        if self.state == CockatielState.SLEEPING:
            self.idle_elapsed = 0.0
            self._change_state(CockatielState.IDLE, duration=2.5)
        elif not self.is_dragging and self.state != CockatielState.FLYING:
            self.grounded = True
            self._change_state(CockatielState.SLEEPING, duration=25.0)

    def set_mascot_scale(self, new_scale: float) -> None:
        self.scale_factor = new_scale
        base_dim = int(240 * max(1.0, new_scale))
        self.canvas_size = QSize(base_dim, base_dim)
        self.resize(self.canvas_size)
        self._sync_widget_position()

    def toggle_sound(self) -> None:
        self.sound_enabled = not self.sound_enabled
        if self.sound_enabled:
            self.play_cockatiel_whistle(short=True)

    def call_to_center(self) -> None:
        work = self.tracker.update_work_area()
        self.is_dragging = False
        self.perched_hwnd = None
        self.last_perched_rect = None
        self.grounded = False
        self.foot_pos = QPointF(float(work.center().x()), float(work.center().y() - 80))
        self.vel = QPointF(0.0, 0.0)
        self._change_state(CockatielState.FALLING, duration=3.0)
        self._sync_widget_position()
        self.raise_()

    def quit_application(self) -> None:
        self.tray_icon.hide()
        self._clear_active_seed()
        for wid in list(self.litter_widgets.values()):
            wid.close()
        QApplication.quit()

    def _count_litter(self, ltype: LitterType) -> int:
        return sum(1 for item in self.litter_items if item.ltype == ltype)

    def _find_non_overlapping_x(self, candidate_x: float, min_dist: float = 36.0) -> Optional[float]:
        scaled_dist = min_dist * max(1.0, self.scale_factor)
        for attempt in range(8):
            offset = 0.0 if attempt == 0 else random.uniform(-90.0, 90.0) * self.scale_factor
            test_x = max(
                self.surface_left_x + 12.0,
                min(self.surface_right_x - 12.0, candidate_x + offset)
            )
            overlap = any(
                abs(item.x - test_x) < scaled_dist and item.perched_hwnd == self.perched_hwnd
                for item in self.litter_items
            )
            if not overlap:
                return test_x
        return None

    def _add_litter_item(self, item: LitterItem) -> None:
        self.litter_items.append(item)
        wid = MiniPropWidget(self, item)
        wid.sync_pos(item.x, item.y)
        self.litter_widgets[id(item)] = wid

    def _drop_ground_feather(self) -> None:
        now = time.perf_counter()
        if (now - self.last_feather_time) < 15.0:
            return
        if self._count_litter(LitterType.DROPPED_FEATHER) >= self.MAX_FEATHERS:
            return

        base_x = self.foot_pos.x() + random.uniform(-24.0, 24.0) * self.scale_factor
        fx = self._find_non_overlapping_x(base_x, min_dist=36.0)
        if fx is None:
            return

        self.last_feather_time = now
        self._add_litter_item(LitterItem(
            ltype=LitterType.DROPPED_FEATHER,
            x=fx,
            y=self.foot_pos.y() - 36.0 * self.scale_factor,
            perched_hwnd=self.perched_hwnd
        ))

    def _drop_poop(self) -> None:
        now = time.perf_counter()
        if (now - self.last_poop_time) < 30.0:
            return
        if self._count_litter(LitterType.DROPPING) >= self.MAX_DROPPINGS:
            return

        back_sign = -1.0 if self.facing_right else 1.0
        base_x = self.foot_pos.x() + back_sign * 16.0 * self.scale_factor
        px = self._find_non_overlapping_x(base_x, min_dist=36.0)
        if px is None:
            return

        self.last_poop_time = now
        self._add_litter_item(LitterItem(
            ltype=LitterType.DROPPING,
            x=px,
            y=self.foot_pos.y() - 10.0 * self.scale_factor,
            perched_hwnd=self.perched_hwnd
        ))

    def play_cockatiel_whistle(self, short: bool = False) -> None:
        if not self.sound_enabled or not HAS_WINSOUND or self.is_chirping_audio:
            return

        melodies = [
            [(1850, 95), (2100, 95), (2450, 140), (1950, 180)],
            [(1600, 110), (1900, 110), (2250, 110), (2600, 170)],
            [(2200, 85), (2550, 130), (2150, 85), (2650, 150)],
            [(1950, 90), (2350, 90), (2050, 90), (2500, 160)],
        ]
        chosen = [(2100, 80), (2550, 120)] if short else random.choice(melodies)

        def _worker():
            self.is_chirping_audio = True
            try:
                for freq, dur in chosen:
                    if not self.sound_enabled:
                        break
                    winsound.Beep(freq, dur)
                    time.sleep(0.035)
            except Exception:
                pass
            finally:
                self.is_chirping_audio = False

        threading.Thread(target=_worker, daemon=True).start()

    def _on_window_scan_tick(self) -> None:
        try:
            self.tracker.ignore_hwnd = int(self.winId())
            self.tracker.scan_windows()

            for item in self.litter_items:
                if item.perched_hwnd is not None:
                    w_info = self.tracker.get_window_by_hwnd(item.perched_hwnd)
                    if w_info is None:
                        item.perched_hwnd = None
                        item.landed = False
                    else:
                        item.x = max(float(w_info.rect.left() + 10), min(float(w_info.rect.right() - 10), item.x))
                        if item.landed:
                            item.y = float(w_info.rect.top()) - 2.0

            if self.is_dragging or self.state == CockatielState.FLYING:
                return

            work = self.tracker.work_area
            if self.grounded:
                if self.perched_hwnd is not None:
                    win = self.tracker.get_window_by_hwnd(self.perched_hwnd)
                    if win is None:
                        self.perched_hwnd = None
                        self.last_perched_rect = None
                        self.grounded = False
                        self._change_state(CockatielState.FALLING, duration=2.0)
                        return

                    if self.last_perched_rect is not None:
                        dx = win.rect.left() - self.last_perched_rect.left()
                        dy = win.rect.top() - self.last_perched_rect.top()
                        if dx != 0 or dy != 0:
                            self.foot_pos.setX(self.foot_pos.x() + dx)
                            self.foot_pos.setY(self.foot_pos.y() + dy)
                            if self.active_seed is not None:
                                self.active_seed.x += dx
                                self.active_seed.y += dy
                            for item in self.litter_items:
                                if item.perched_hwnd == self.perched_hwnd:
                                    item.x += dx
                                    item.y += dy

                    self.last_perched_rect = QRect(win.rect)
                    margin = 16.0 * self.scale_factor
                    self.surface_left_x = float(win.rect.left() + margin)
                    self.surface_right_x = float(win.rect.right() - margin)
                    self.foot_pos.setY(float(win.rect.top()))

                    if self.surface_right_x <= self.surface_left_x or not (
                        self.surface_left_x - 10.0 <= self.foot_pos.x() <= self.surface_right_x + 10.0
                    ):
                        self.perched_hwnd = None
                        self.last_perched_rect = None
                        self.grounded = False
                        self._change_state(CockatielState.FALLING, duration=2.0)
                        return

                    if self.tracker._is_point_occluded(self.foot_pos.x(), self.foot_pos.y() - 12.0, win.hwnd):
                        self.perched_hwnd = None
                        self.last_perched_rect = None
                        self.grounded = False
                        self._change_state(CockatielState.FALLING, duration=2.0)
                else:
                    margin = 16.0 * self.scale_factor
                    self.surface_left_x = float(work.left() + margin)
                    self.surface_right_x = float(work.right() - margin)
                    self.foot_pos.setY(float(work.bottom()))
        except Exception:
            pass

    def _sync_widget_position(self) -> None:
        cx = self.canvas_size.width() * 0.5
        cy = self.canvas_size.height() * 0.78

        top_left_x = int(round(self.foot_pos.x() - cx))
        top_left_y = int(round(self.foot_pos.y() - cy))
        self.move(top_left_x, top_left_y)

        hitbox = self.renderer.get_hitbox_local(self.scale_factor)
        hitbox.translate(cx, cy)
        hitbox.adjust(-14, -18, 14, 12)
        base_rect = hitbox.toAlignedRect().intersected(
            QRect(0, 0, self.canvas_size.width(), self.canvas_size.height())
        )
        if not base_rect.isEmpty():
            self.setMask(QRegion(base_rect))

    def _change_state(self, new_state: CockatielState, duration: float = 3.0) -> None:
        self.state = new_state
        self.state_timer = duration
        self.particle_spawn_accum = 0.0

        if new_state == CockatielState.PREENING:
            self.preened_feather_dropped = False

        elif new_state == CockatielState.WALKING:
            if self.foot_pos.x() <= self.surface_left_x + 25.0:
                self.walk_dir = 1
            elif self.foot_pos.x() >= self.surface_right_x - 25.0:
                self.walk_dir = -1
            else:
                self.walk_dir = random.choice([-1, 1])
            self.facing_right = (self.walk_dir > 0)

        elif new_state == CockatielState.SINGING:
            self.play_cockatiel_whistle()

    def _choose_next_grounded_state(self) -> None:
        if self.active_seed is not None:
            self._change_state(CockatielState.EATING, duration=12.0)
            return

        if self.idle_elapsed > 35.0:
            self._change_state(CockatielState.SLEEPING, duration=random.uniform(18.0, 35.0))
            return

        weights = [
            (CockatielState.IDLE, 0.34, random.uniform(2.0, 4.5)),
            (CockatielState.WALKING, 0.32, random.uniform(2.2, 5.2)),
            (CockatielState.SCRATCHING, 0.12, random.uniform(2.5, 3.8)),
            (CockatielState.PREENING, 0.11, random.uniform(2.8, 4.2)),
            (CockatielState.SINGING, 0.11, random.uniform(2.4, 3.6)),
        ]
        r = random.random()
        cum = 0.0
        for st, w, dur in weights:
            cum += w
            if r <= cum:
                self._change_state(st, dur)
                return
        self._change_state(CockatielState.IDLE, 2.5)

    def _on_frame_tick(self) -> None:
        try:
            now = time.perf_counter()
            dt = min(0.05, max(0.001, now - self.last_frame_time))
            self.last_frame_time = now
            self.anim_time += dt

            if not self.is_dragging:
                self.idle_elapsed += dt

            if self.pet_cooldown > 0.0:
                self.pet_cooldown -= dt
            if self.pet_rub_accumulator > 0.0:
                self.pet_rub_accumulator = max(0.0, self.pet_rub_accumulator - dt * 45.0)
                if self.pet_rub_accumulator < 8.0:
                    self.is_being_petted = False

            self._update_blinking(dt)
            self._update_physics_and_behavior(dt)

            if self.grounded and not self.is_dragging and self.state not in (CockatielState.SLEEPING, CockatielState.FLYING):
                self.shed_timer -= dt
                if self.shed_timer <= 0.0:
                    self._drop_ground_feather()
                    self.shed_timer = random.uniform(28.0, 48.0)

                self.poop_timer -= dt
                if self.poop_timer <= 0.0:
                    self._drop_poop()
                    self.poop_timer = random.uniform(50.0, 80.0)

            # Tek aktif çekirdek penceresini güncelle
            if self.active_seed is not None and self.seed_widget is not None:
                self.active_seed.update(dt, self.foot_pos.y())
                self.seed_widget.sync_pos(self.active_seed.x, self.active_seed.y)

            # Yerdeki tüy ve pislik mini pencerelerini güncelle
            work_bottom = float(self.tracker.work_area.bottom())
            updated_litter: List[LitterItem] = []
            for item in self.litter_items:
                ground_y = work_bottom
                if item.perched_hwnd is not None:
                    w_info = self.tracker.get_window_by_hwnd(item.perched_hwnd)
                    if w_info is not None:
                        ground_y = float(w_info.rect.top())
                wid = self.litter_widgets.get(id(item))
                is_holding = wid.is_holding if wid is not None else False
                if item.update(dt, ground_y, is_holding):
                    updated_litter.append(item)
                    if wid is not None:
                        wid.sync_pos(item.x, item.y)
                else:
                    if wid is not None:
                        wid.hide()
                        wid.deleteLater()
                        del self.litter_widgets[id(item)]
                    self._spawn_clean_sparkles(item.x, item.y)
            self.litter_items = updated_litter

            self.particles = [p for p in self.particles if p.update(dt)]

            self._compute_pose(dt)
            self._sync_widget_position()
            self.update()
        except Exception:
            pass

    def _update_blinking(self, dt: float) -> None:
        self.blink_timer -= dt
        if self.is_blinking:
            if self.blink_timer <= 0.0:
                self.is_blinking = False
                self.blink_timer = random.uniform(2.2, 5.2)
        else:
            if self.blink_timer <= 0.0:
                self.is_blinking = True
                self.blink_timer = 0.13

    def _update_physics_and_behavior(self, dt: float) -> None:
        if self.is_dragging:
            self.state = CockatielState.DRAGGED
            return

        if self.state == CockatielState.FLYING:
            self.fly_progress += dt / max(0.1, self.fly_duration)
            u = min(1.0, self.fly_progress)

            if self.fly_target_hwnd is not None:
                win_info = self.tracker.get_window_by_hwnd(self.fly_target_hwnd)
                if win_info is None:
                    self.grounded = False
                    self.perched_hwnd = None
                    self._change_state(CockatielState.FALLING, 2.0)
                    return
                margin = 20.0 * self.scale_factor
                left_x = float(win_info.rect.left() + margin)
                right_x = float(win_info.rect.right() - margin)
                tx = max(left_x, min(right_x, self.fly_target.x()))
                ty = float(win_info.rect.top())
                self.fly_target = QPointF(tx, ty)
                self.fly_target_bounds = (left_x, right_x)

            ease = u * u * (3.0 - 2.0 * u)
            nx = self.fly_start.x() + (self.fly_target.x() - self.fly_start.x()) * ease
            base_ny = self.fly_start.y() + (self.fly_target.y() - self.fly_start.y()) * ease
            arc_offset = math.sin(u * math.pi) * self.fly_arc_height
            ny = base_ny - arc_offset

            self.foot_pos = QPointF(nx, ny)
            self.facing_right = (self.fly_target.x() >= self.fly_start.x())

            if u >= 1.0:
                self.foot_pos = QPointF(self.fly_target.x(), self.fly_target.y())
                self.grounded = True
                self.perched_hwnd = self.fly_target_hwnd
                win_info = self.tracker.get_window_by_hwnd(self.perched_hwnd) if self.perched_hwnd is not None else None
                self.last_perched_rect = QRect(win_info.rect) if win_info is not None else None
                self.surface_left_x, self.surface_right_x = self.fly_target_bounds
                self.land_squash_timer = 0.22
                self._change_state(CockatielState.IDLE, random.uniform(2.0, 3.8))
            return

        if not self.grounded:
            self.state = CockatielState.FALLING
            prev_y = self.foot_pos.y()

            self.vel.setY(min(self.terminal_vel_y, self.vel.y() + self.gravity * dt))
            self.vel.setX(self.vel.x() * (1.0 - 1.8 * dt))

            new_x = self.foot_pos.x() + self.vel.x() * dt
            new_y = self.foot_pos.y() + self.vel.y() * dt

            work = self.tracker.work_area
            margin = 20.0 * self.scale_factor
            if new_x < work.left() + margin:
                new_x = float(work.left() + margin)
                self.vel.setX(abs(self.vel.x()) * 0.5)
                self.facing_right = True
            elif new_x > work.right() - margin:
                new_x = float(work.right() - margin)
                self.vel.setX(-abs(self.vel.x()) * 0.5)
                self.facing_right = False

            if self.vel.y() >= 0.0:
                hwnd, land_y, left_x, right_x = self.tracker.find_landing_surface(
                    new_x, prev_y, new_y, margin=16.0 * self.scale_factor
                )
                if hwnd != -1:
                    self.foot_pos = QPointF(new_x, land_y)
                    self.vel = QPointF(0.0, 0.0)
                    self.grounded = True
                    self.perched_hwnd = hwnd
                    win_info = self.tracker.get_window_by_hwnd(hwnd) if hwnd is not None else None
                    self.last_perched_rect = QRect(win_info.rect) if win_info is not None else None
                    self.surface_left_x = left_x
                    self.surface_right_x = right_x
                    self.land_squash_timer = 0.24
                    if self.active_seed is not None:
                        self._change_state(CockatielState.EATING, 12.0)
                    else:
                        self._change_state(CockatielState.IDLE, random.uniform(1.5, 3.0))
                    return

            self.foot_pos = QPointF(new_x, new_y)
            return

        if self.state not in (CockatielState.EATING, CockatielState.SLEEPING) and not self.is_being_petted:
            self.next_flight_timer -= dt
            if self.next_flight_timer <= 0.0:
                self.start_random_flight()
                return

        self.state_timer -= dt

        if self.state == CockatielState.WALKING:
            speed = 58.0 * self.scale_factor
            next_x = self.foot_pos.x() + self.walk_dir * speed * dt

            if next_x <= self.surface_left_x:
                next_x = self.surface_left_x
                if self.perched_hwnd is not None and random.random() < 0.22:
                    self._hop_off_edge(-1)
                    return
                self.walk_dir = 1
                self.facing_right = True
                self._change_state(CockatielState.IDLE, random.uniform(0.9, 1.8))

            elif next_x >= self.surface_right_x:
                next_x = self.surface_right_x
                if self.perched_hwnd is not None and random.random() < 0.22:
                    self._hop_off_edge(1)
                    return
                self.walk_dir = -1
                self.facing_right = False
                self._change_state(CockatielState.IDLE, random.uniform(0.9, 1.8))
            else:
                self.foot_pos.setX(next_x)

        elif self.state == CockatielState.EATING:
            if self.active_seed is None:
                self._change_state(CockatielState.IDLE, 2.0)
            else:
                dx = self.active_seed.x - self.foot_pos.x()
                reach = 19.0 * self.scale_factor
                if abs(dx) > reach:
                    self.facing_right = (dx > 0)
                    step = math.copysign(min(abs(dx) - reach + 1.0, 72.0 * self.scale_factor * dt), dx)
                    self.foot_pos.setX(self.foot_pos.x() + step)
                elif self.active_seed.landed:
                    self.facing_right = (dx >= 0)
                    self.particle_spawn_accum += dt
                    if self.particle_spawn_accum >= 0.42:
                        self.particle_spawn_accum = 0.0
                        self.active_seed.bites_left -= 1
                        self._spawn_seed_shells(self.active_seed.x, self.active_seed.y)
                        if self.active_seed.bites_left <= 0:
                            self._clear_active_seed()
                            self._spawn_hearts(count=2)
                            self._change_state(CockatielState.SINGING, 2.5)
                            return

        elif self.state == CockatielState.SINGING:
            self.particle_spawn_accum += dt
            if self.particle_spawn_accum >= 0.42:
                self.particle_spawn_accum = 0.0
                self._spawn_music_note()

        elif self.state == CockatielState.PREENING:
            self.particle_spawn_accum += dt
            if not self.preened_feather_dropped and self.particle_spawn_accum >= 1.6:
                self.preened_feather_dropped = True
                self._drop_ground_feather()

        elif self.state == CockatielState.SLEEPING:
            self.particle_spawn_accum += dt
            if self.particle_spawn_accum >= 1.35:
                self.particle_spawn_accum = 0.0
                self._spawn_zzz()

        if self.state_timer <= 0.0 and self.state != CockatielState.EATING:
            self._choose_next_grounded_state()

    def _hop_off_edge(self, direction: int) -> None:
        self.grounded = False
        self.perched_hwnd = None
        self.last_perched_rect = None
        self.foot_pos.setX(self.foot_pos.x() + direction * 24.0 * self.scale_factor)
        self.vel = QPointF(direction * 65.0, -140.0)
        self._change_state(CockatielState.FALLING, 2.0)

    def _lerp(self, a: float, b: float, t: float) -> float:
        return a + (b - a) * min(1.0, max(0.0, t))

    def _compute_pose(self, dt: float) -> None:
        t = self.anim_time
        rate = 12.0 * dt
        p = self.pose
        p.facing_right = self.facing_right

        target_crest = 48.0
        target_tilt = 0.0
        target_bob = 0.0
        target_turn_back = 0.0
        target_beak = 0.0
        target_eye = 0.0 if self.is_blinking else 1.0
        target_puff = 1.0
        target_wing_spread = 0.0
        target_wing_flap = 0.0
        target_tail = math.sin(t * 2.2) * 3.5
        target_scratch = 0.0
        target_pitch = 0.0
        p.cheek_glow = 1.0

        p.breath_scale = 1.0 + math.sin(t * 3.2) * 0.018

        if self.land_squash_timer > 0.0:
            self.land_squash_timer -= dt
            s_phase = math.sin((self.land_squash_timer / 0.24) * math.pi)
            p.squash_x = 1.0 + s_phase * 0.16
            p.squash_y = 1.0 - s_phase * 0.14
        else:
            p.squash_x = self._lerp(p.squash_x, 1.0, rate)
            p.squash_y = self._lerp(p.squash_y, 1.0, rate)

        cursor = QCursor.pos()
        dx_mouse = cursor.x() - self.foot_pos.x()
        dy_mouse = cursor.y() - (self.foot_pos.y() - 68.0 * self.scale_factor)
        dist_mouse = math.hypot(dx_mouse, dy_mouse)
        dir_sign = 1.0 if self.facing_right else -1.0
        p.eye_look_x = max(-1.0, min(1.0, (dx_mouse * dir_sign) / 180.0))
        p.eye_look_y = max(-1.0, min(1.0, dy_mouse / 180.0))

        left_ft = QPointF(0.0, 0.0)
        right_ft = QPointF(0.0, 0.0)

        if self.is_being_petted:
            target_crest = 18.0
            target_tilt = -16.0
            target_bob = 2.5 + math.sin(t * 8.0) * 1.2
            target_eye = 0.28
            target_puff = 1.12
            p.cheek_glow = 1.3

        elif self.state == CockatielState.FLYING:
            target_crest = 68.0
            target_tilt = -10.0
            target_pitch = 16.0
            target_wing_spread = 1.0
            target_wing_flap = math.sin(t * 28.0) * 28.0
            target_tail = -14.0 + math.sin(t * 14.0) * 4.0
            left_ft = QPointF(-4.0, -3.0)
            right_ft = QPointF(-2.0, -3.0)

        elif self.state == CockatielState.IDLE:
            target_crest = 48.0 + math.sin(t * 1.5) * 4.0
            if dist_mouse < 190.0 * self.scale_factor:
                target_crest = 72.0
                target_tilt = math.sin(t * 2.0) * 8.0 + 14.0
                if abs(dx_mouse) > 25.0:
                    self.facing_right = (dx_mouse > 0)
            else:
                target_tilt = math.sin(t * 0.9) * 4.0

        elif self.state == CockatielState.WALKING:
            stride = math.sin(t * 13.0)
            stride_cos = math.cos(t * 13.0)
            target_crest = 44.0 + abs(stride) * 5.0
            target_bob = abs(stride) * 2.4
            target_tilt = stride * 4.5
            target_tail = stride * 7.0
            left_ft = QPointF(stride * 5.5, min(0.0, stride_cos * 3.5))
            right_ft = QPointF(-stride * 5.5, min(0.0, -stride_cos * 3.5))

        elif self.state == CockatielState.SCRATCHING:
            target_crest = 22.0
            target_tilt = -20.0
            target_bob = 3.0
            target_eye = 0.30
            target_scratch = 1.0

        elif self.state == CockatielState.PREENING:
            target_crest = 26.0
            target_turn_back = 1.0
            target_tilt = -12.0
            target_bob = 3.5 + math.sin(t * 14.0) * 2.2
            target_eye = 0.32
            target_puff = 1.14

        elif self.state == CockatielState.SINGING:
            bob_wave = math.sin(t * 15.0)
            target_crest = 84.0 + bob_wave * 4.0
            target_bob = bob_wave * 5.2
            target_tilt = bob_wave * 8.0
            target_beak = max(0.0, math.sin(t * 18.0)) * 0.95
            target_tail = bob_wave * 6.0

        elif self.state == CockatielState.SLEEPING:
            target_crest = 16.0
            target_tilt = -6.0
            target_bob = 4.5
            target_eye = 0.0
            target_puff = 1.24
            target_tail = math.sin(t * 1.1) * 1.5

        elif self.state == CockatielState.DRAGGED:
            target_crest = 90.0
            target_eye = 1.22
            target_beak = 0.35 if math.sin(t * 12.0) > 0.3 else 0.0
            target_wing_spread = 0.65
            target_wing_flap = math.sin(t * 24.0) * 22.0
            target_tail = math.sin(t * 16.0) * 12.0
            left_ft = QPointF(math.sin(t * 18.0) * 4.0, 4.0)
            right_ft = QPointF(-math.sin(t * 18.0) * 4.0, 4.0)

        elif self.state == CockatielState.FALLING:
            target_crest = 82.0
            target_eye = 1.12
            target_wing_spread = 0.95
            target_wing_flap = math.sin(t * 22.0) * 16.0
            target_tail = -10.0 + math.sin(t * 10.0) * 5.0
            left_ft = QPointF(-2.0, 3.0)
            right_ft = QPointF(2.0, 3.0)

        elif self.state == CockatielState.EATING:
            if self.active_seed is not None and abs(self.active_seed.x - self.foot_pos.x()) > 20.0 * self.scale_factor:
                stride = math.sin(t * 14.0)
                stride_cos = math.cos(t * 14.0)
                target_crest = 62.0
                target_bob = abs(stride) * 2.2
                target_tilt = stride * 4.0
                left_ft = QPointF(stride * 5.5, min(0.0, stride_cos * 3.5))
                right_ft = QPointF(-stride * 5.5, min(0.0, -stride_cos * 3.5))
            else:
                peck = max(0.0, math.sin(t * 13.0))
                target_crest = 54.0
                target_bob = 6.0 + peck * 11.0
                target_tilt = 14.0 + peck * 22.0
                target_beak = peck * 0.8

        p.crest_angle_deg = self._lerp(p.crest_angle_deg, target_crest, rate)
        p.head_tilt_deg = self._lerp(p.head_tilt_deg, target_tilt, rate)
        p.head_bob_y = self._lerp(p.head_bob_y, target_bob, rate * 1.3)
        p.head_turn_back = self._lerp(p.head_turn_back, target_turn_back, rate)
        p.beak_open = self._lerp(p.beak_open, target_beak, rate * 1.8)
        p.eye_openness = self._lerp(p.eye_openness, target_eye, rate * 1.8)
        p.body_puff = self._lerp(p.body_puff, target_puff, rate * 0.8)
        p.wing_spread = self._lerp(p.wing_spread, target_wing_spread, rate * 1.4)
        p.wing_flap_angle = target_wing_flap
        p.tail_wag_deg = self._lerp(p.tail_wag_deg, target_tail, rate)
        p.scratch_foot_up = self._lerp(p.scratch_foot_up, target_scratch, rate * 1.4)
        p.body_pitch_deg = self._lerp(p.body_pitch_deg, target_pitch, rate * 1.4)
        p.left_foot_offset = left_ft
        p.right_foot_offset = right_ft

    def _local_origin(self) -> QPointF:
        return QPointF(self.canvas_size.width() * 0.5, self.canvas_size.height() * 0.78)

    def _spawn_hearts(self, count: int = 1) -> None:
        org = self._local_origin()
        for _ in range(count):
            self.particles.append(Particle(
                ptype=ParticleType.HEART,
                x=org.x() + random.uniform(-16, 16) * self.scale_factor,
                y=org.y() - random.uniform(76, 92) * self.scale_factor,
                vx=random.uniform(-12, 12),
                vy=random.uniform(-42, -26),
                life=1.25,
                max_life=1.25,
                size=random.uniform(7.5, 10.5) * self.scale_factor,
                color=random.choice([QColor("#FF5E99"), QColor("#FF7EB3"), QColor("#FF477E")])
            ))

    def _spawn_music_note(self) -> None:
        org = self._local_origin()
        dir_sign = 1.0 if self.facing_right else -1.0
        self.particles.append(Particle(
            ptype=ParticleType.NOTE,
            x=org.x() + dir_sign * 20.0 * self.scale_factor,
            y=org.y() - 78.0 * self.scale_factor,
            vx=dir_sign * random.uniform(14, 28),
            vy=random.uniform(-48, -32),
            life=1.4,
            max_life=1.4,
            size=13.0 * self.scale_factor,
            text=random.choice(["♪", "♫", "♩"]),
            color=random.choice([QColor("#FF8C00"), QColor("#FF5E5B"), QColor("#2EC4B6")])
        ))

    def _spawn_zzz(self) -> None:
        org = self._local_origin()
        self.particles.append(Particle(
            ptype=ParticleType.ZZZ,
            x=org.x() + random.uniform(-6, 10) * self.scale_factor,
            y=org.y() - 82.0 * self.scale_factor,
            vx=random.uniform(6, 14),
            vy=-24.0,
            life=1.9,
            max_life=1.9,
            size=12.0 * self.scale_factor,
            text="zZz",
            color=QColor("#7B8CDE")
        ))

    def _spawn_seed_shells(self, world_x: float, world_y: float) -> None:
        org = self._local_origin()
        lx = org.x() + (world_x - self.foot_pos.x())
        ly = org.y() + (world_y - self.foot_pos.y())
        for _ in range(2):
            self.particles.append(Particle(
                ptype=ParticleType.SEED_SHELL,
                x=lx,
                y=ly - 3.0,
                vx=random.uniform(-45, 45),
                vy=random.uniform(-95, -55),
                life=0.65,
                max_life=0.65,
                size=4.2 * self.scale_factor,
                rotation=random.uniform(0, 360),
                vrot=random.uniform(-240, 240),
                color=QColor("#48484C")
            ))

    def _spawn_clean_sparkles(self, world_x: float, world_y: float) -> None:
        org = self._local_origin()
        lx = org.x() + (world_x - self.foot_pos.x())
        ly = org.y() + (world_y - self.foot_pos.y())
        for _ in range(5):
            self.particles.append(Particle(
                ptype=ParticleType.CLEAN_SPARKLE,
                x=lx + random.uniform(-12, 12),
                y=ly + random.uniform(-12, 4),
                vx=random.uniform(-35, 35),
                vy=random.uniform(-45, -15),
                life=0.65,
                max_life=0.65,
                size=6.5 * self.scale_factor,
                color=random.choice([QColor("#70E000"), QColor("#FFE84D"), QColor("#FFFFFF")])
            ))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Önceki karedeki DWM tampon izlerini temizle
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        org = self._local_origin()
        self.renderer.render(painter, org, self.scale_factor, self.pose)

        for particle in self.particles:
            particle.draw(painter)

        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.idle_elapsed = 0.0
            self.is_dragging = True
            self.grounded = False
            self.perched_hwnd = None
            self.last_perched_rect = None
            self.vel = QPointF(0.0, 0.0)

            global_pos = event.globalPosition()
            self.drag_offset = QPointF(
                global_pos.x() - self.foot_pos.x(),
                global_pos.y() - self.foot_pos.y()
            )
            self.drag_history.clear()
            self.drag_history.append((time.perf_counter(), QPointF(global_pos.x(), global_pos.y())))
            self._change_state(CockatielState.DRAGGED, 1.0)
            event.accept()

        elif event.button() == Qt.MouseButton.RightButton:
            self.idle_elapsed = 0.0
            self._active_menu = self._build_context_menu()
            self._active_menu.popup(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        global_pos = event.globalPosition()
        now = time.perf_counter()

        if self.is_dragging:
            new_foot_x = global_pos.x() - self.drag_offset.x()
            new_foot_y = global_pos.y() - self.drag_offset.y()
            self.foot_pos = QPointF(new_foot_x, new_foot_y)

            self.drag_history.append((now, QPointF(global_pos.x(), global_pos.y())))
            self.drag_history = [(ts, pt) for ts, pt in self.drag_history if now - ts <= 0.09]
            self._sync_widget_position()
            event.accept()
            return

        local_pos = event.position()
        org = self._local_origin()
        head_center = QPointF(org.x(), org.y() - 72.0 * self.scale_factor)
        dist_to_head = math.hypot(local_pos.x() - head_center.x(), local_pos.y() - head_center.y())

        if dist_to_head <= 34.0 * self.scale_factor and self.grounded:
            if self.last_hover_pos is not None:
                dx = abs(local_pos.x() - self.last_hover_pos.x())
                self.pet_rub_accumulator += dx
                if self.pet_rub_accumulator >= 22.0:
                    self.idle_elapsed = 0.0
                    self.is_being_petted = True
                    if self.state == CockatielState.SLEEPING:
                        self._change_state(CockatielState.IDLE, 3.0)
                    if self.pet_cooldown <= 0.0:
                        self._spawn_hearts(count=1)
                        self.pet_cooldown = 0.42

        self.last_hover_pos = local_pos
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.is_dragging:
            self.is_dragging = False

            if len(self.drag_history) >= 2:
                t0, p0 = self.drag_history[0]
                t1, p1 = self.drag_history[-1]
                dt = max(0.015, t1 - t0)
                vx = max(-950.0, min(950.0, (p1.x() - p0.x()) / dt))
                vy = max(-950.0, min(950.0, (p1.y() - p0.y()) / dt))
                self.vel = QPointF(vx * 0.72, vy * 0.72)
                if abs(vx) > 40.0:
                    self.facing_right = (vx > 0)
            else:
                self.vel = QPointF(0.0, 0.0)

            self._change_state(CockatielState.FALLING, 2.0)
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_dragging = False
            self.idle_elapsed = 0.0
            self._spawn_hearts(count=2)
            self._spawn_music_note()
            if not self.grounded:
                self._change_state(CockatielState.FALLING, 2.0)
                self.play_cockatiel_whistle(short=True)
            else:
                self.trigger_singing()
            event.accept()


# ==============================================================================
# 7. UYGULAMA GİRİŞ NOKTASI
# ==============================================================================

def _global_exception_hook(exc_type, exc_value, exc_tb) -> None:
    pass


def main() -> None:
    sys.excepthook = _global_exception_hook

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    ensure_desktop_shortcut()

    mascot = DesktopMascot()
    mascot.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()