import ctypes
import json
import logging
import math
import sys
from http.client import HTTPConnection, HTTPException
from logging.handlers import RotatingFileHandler
from statistics import median
from time import monotonic, sleep

import pyautogui
import pywinauto
import win32api
import win32con
import win32event
import win32gui
import win32ui
import winerror

IN_PROGRESS = 'InProgress'
OFF = 'off'          # the game is not running
API_OFF = 'API is off'  # the game is running, but its API does not respond
UNKNOWN = 'unknown'  # the game is running, but its answer was unusable

POLL_INTERVAL = 3
MATCH_START_DELAY = 10  # the emote button is not clickable right away
RETRY_INTERVAL = 5
REQUEST_TIMEOUT = 5
API_START_TIMEOUT = 30  # the API may need some time after the game has started
CLICK_EFFECT_DELAY = 1  # time for the icon to change after a click

# center of the opponent's emote button in a game picture of the reference size
BUTTON_POSITION = (312, 40)
REFERENCE_SIZE = (1440, 1080)
# the game keeps its picture between these shapes and adds bars in wider or narrower windows
MIN_ASPECT = 4 / 3
MAX_ASPECT = 2

MUTED = 'muted'
UNMUTED = 'unmuted'
# points to sample, relative to the button center: the icon itself and the dark panel around it
ICON_POINTS = ((0, -14), (-15, 0), (15, 0), (0, 0), (0, 15))
PANEL_POINTS = ((-31, 0), (26, 0))
# average brightness (0-255); measured: panel ~26, muted icon ~92-102, unmuted icon ~184-214
PANEL_MAX = 60
MUTED_RANGE = (75, 135)
UNMUTED_RANGE = (160, 240)

PW_CLIENTONLY = 1
PW_RENDERFULLCONTENT = 2


class Screenshot:
    def __init__(self, width, height, data):
        self.width = width
        self.height = height
        self.data = data  # 4 bytes per pixel

    def brightness(self, x, y):
        if not (0 <= x < self.width and 0 <= y < self.height):
            return 255
        i = (y * self.width + x) * 4
        return (self.data[i] + self.data[i + 1] + self.data[i + 2]) // 3


def take_screenshot(hwnd):
    """Capture the game area. Works while the window is covered by others."""
    _, _, width, height = win32gui.GetClientRect(hwnd)
    window_dc = win32gui.GetWindowDC(hwnd)
    source_dc = win32ui.CreateDCFromHandle(window_dc)
    memory_dc = source_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    try:
        bitmap.CreateCompatibleBitmap(source_dc, width, height)
        memory_dc.SelectObject(bitmap)
        ctypes.windll.user32.PrintWindow(hwnd, memory_dc.GetSafeHdc(), PW_CLIENTONLY | PW_RENDERFULLCONTENT)
        return Screenshot(width, height, bitmap.GetBitmapBits(True))
    finally:
        memory_dc.DeleteDC()
        source_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, window_dc)
        win32gui.DeleteObject(bitmap.GetHandle())


def locate_button(width, height):
    """Return (x, y, scale) of the emote button for a game area of the given size."""
    picture_width = min(width, height * MAX_ASPECT)
    picture_height = min(height, width / MIN_ASPECT)
    # the game UI scales with the square root of the picture area
    scale = math.sqrt(picture_width * picture_height / math.prod(REFERENCE_SIZE))
    x = (width - picture_width) / 2 + BUTTON_POSITION[0] * scale
    y = (height - picture_height) / 2 + BUTTON_POSITION[1] * scale
    return round(x), round(y), scale


def find_emote_button(screenshot):
    """Return (state, position) of the opponent's emote button, or (None, None) if it is not visible."""
    x, y, scale = locate_button(screenshot.width, screenshot.height)

    def sample(points):
        return [screenshot.brightness(x + round(dx * scale), y + round(dy * scale)) for dx, dy in points]

    if max(sample(PANEL_POINTS)) > PANEL_MAX:
        return None, None
    # the median tolerates points that land on the eyes or the mouth
    value = median(sample(ICON_POINTS))
    for state, (low, high) in ((MUTED, MUTED_RANGE), (UNMUTED, UNMUTED_RANGE)):
        if low <= value <= high:
            return state, (x, y)
    return None, None


def raise_window(hwnd):
    """Put the window above the others without focusing it, which Windows often denies to background apps."""
    if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOPMOST:
        return
    flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, 0, 0, 0, 0, flags)
    win32gui.SetWindowPos(hwnd, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, flags)


def is_game_open():
    return bool(win32gui.FindWindow('UnityWndClass', 'Legends of Runeterra'))


class Main:
    def __init__(self, port=21337):
        self.port = port
        self.state = None
        self.muted = False  # whether emotes are already disabled in this match
        self.unreachable_since = None  # when the game was first seen running without its API

    def get_game_state(self):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=REQUEST_TIMEOUT)
        try:
            connection.request('GET', '/positional-rectangles')
            response = connection.getresponse()
            self.unreachable_since = None
            if response.status != 200:
                return UNKNOWN
            return json.loads(response.read())['GameState']
        except TimeoutError:
            return UNKNOWN
        except ConnectionError:
            return self.get_unreachable_state()
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            return UNKNOWN
        finally:
            connection.close()

    def get_unreachable_state(self):
        """Tell a closed game from a loading one and from one with its API turned off."""
        if not is_game_open():
            self.unreachable_since = None
            return OFF
        if self.unreachable_since is None:
            self.unreachable_since = monotonic()
        if monotonic() - self.unreachable_since < API_START_TIMEOUT:
            return None
        return API_OFF

    def disable_emote(self):
        """Mute the opponent unless already muted. Return True only if the icon shows it worked."""
        try:
            app = pywinauto.Application().connect(path='LoR.exe')
            hwnd = app.UnityWndClass.wrapper_object().handle
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)  # a minimized window has nothing to read

            # the button is a toggle, so clicking it blindly could turn emotes back on
            emote_state, position = find_emote_button(take_screenshot(hwnd))
            if emote_state == MUTED:
                logging.info('emote already disabled')
                return True
            if emote_state is None:
                logging.info('emote button is not visible yet')
                return False

            self.click_button(hwnd, position)
            sleep(CLICK_EFFECT_DELAY)
            if find_emote_button(take_screenshot(hwnd))[0] == MUTED:
                logging.info('emote disabled')
                return True
            logging.warning('clicked, but the emote is not disabled')
        except Exception as e:
            # pywinauto errors share no base class: the game may have closed, the PC may be locked, etc.
            logging.warning(f'could not disable emote: {type(e).__name__}: {str(e).strip()}')
        return False

    def click_button(self, hwnd, position):
        # a real click is required: the game ignores click messages posted to its window
        target = win32gui.ClientToScreen(hwnd, position)
        raise_window(hwnd)
        if win32gui.GetAncestor(win32gui.WindowFromPoint(target), win32con.GA_ROOT) != hwnd:
            raise RuntimeError('another window covers the emote button')
        old_position = pyautogui.position()
        try:
            pywinauto.mouse.click(coords=target)
        finally:
            pywinauto.mouse.move(coords=old_position)

    def step(self):
        """Poll the game once, act if needed and return the delay before the next poll."""
        state = self.get_game_state()
        if state == UNKNOWN:
            # keep the last known state: a glitch mid-match must not cause a second click
            return POLL_INTERVAL

        if state != self.state:
            logging.info(f'game state: {state}')
            self.state = state
            self.muted = False
            if state == IN_PROGRESS:
                return MATCH_START_DELAY

        if state == IN_PROGRESS and not self.muted:
            self.muted = self.disable_emote()
            if not self.muted:
                return RETRY_INTERVAL
        return POLL_INTERVAL

    def run(self):
        logging.info('starting')
        while True:
            sleep(self.step())


def acquire_single_instance():
    """Return a handle to keep until exit, or None if another copy is already running.

    Two copies could click the toggle one after another and turn emotes back on.
    """
    handle = win32event.CreateMutex(None, False, 'RuneterraEmoteDisabler')
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return None
    return handle


def setup_logging(filename, handler):
    """Log to a file and to one more handler, such as the console."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(message)s',
        datefmt='%m/%d/%Y %I:%M:%S %p',
        handlers=[
            RotatingFileHandler(filename, maxBytes=1_000_000, backupCount=1),
            handler,
        ],
    )


if __name__ == '__main__':
    instance = acquire_single_instance()
    if instance is None:
        sys.exit('another copy is already running')
    setup_logging('log.txt', logging.StreamHandler())
    try:
        Main().run()
    except KeyboardInterrupt:
        logging.info('stopped')
