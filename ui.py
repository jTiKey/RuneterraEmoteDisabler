import ctypes
import logging
import math
import os
import queue
import sys
import threading
import time
from collections import deque
from pathlib import Path
from tkinter import font

import customtkinter as ctk
import win32con
import win32gui
from PIL import Image, ImageDraw

import main

TITLE = 'Runeterra Emote Disabler'
REFRESH_MS = 300
EVENT_COUNT = 5

# (light theme, dark theme)
PAPER = ('#ffffff', '#000000')
INK = ('#000000', '#ffffff')
SUBTLE = ('#616161', '#a0a0a0')
HOVER = ('#ededed', '#262626')
INK_HOVER = ('#333333', '#d0d0d0')

# the face shows the status, each value goes from 0 to 1:
# how open the eyes are, how wide the smile is (negative is a frown), how filled the face is, how crossed the mouth is
ASLEEP = (0, 0, 0, 0)
WORRIED = (1, -0.6, 0, 0)
READY = (1, 0.3, 0, 0)
GRINNING = (1, 1, 0, 0)
MUTED = (1, 0, 1, 1)
FACE_SIZE = 116
FACE_FRAMES = 14
FRAME_MS = 16

DWMWA_CAPTION_COLOR = 35
SPI_GETCLIENTAREAANIMATION = 0x1042

EVENTS = {
    'starting': 'App started',
    'paused': 'Paused',
    'resumed': 'Resumed',
    f'game state: {main.OFF}': 'Game is not running',
    'game state: None': 'Game is loading',
    f'game state: {main.API_OFF}': 'The game API is off',
    'game state: Menus': 'In the menus',
    f'game state: {main.IN_PROGRESS}': 'Match started',
    'emote disabled': 'Opponent muted',
    'emote already disabled': 'Opponent was already muted',
    'emote button is not visible yet': 'Looking for the emote button',
    'clicked, but the emote is not disabled': 'The click had no effect, trying again',
    'unexpected error': 'Something went wrong, see the log file',
}


def describe(enabled, state, muted):
    """Return (face, title, details) for the current status."""
    if not enabled:
        return ASLEEP, 'Paused', "Opponents won't be muted until you resume."
    if state == main.OFF:
        return ASLEEP, 'Waiting for the game', 'Start Legends of Runeterra whenever you like.'
    if state == main.API_OFF:
        return WORRIED, 'The game API is off', (
            'In the game, open Options > Third party tools\n'
            'and turn on "Enable third party endpoints", port 21337.'
        )
    if state == main.IN_PROGRESS:
        if muted:
            return MUTED, 'Opponent muted', 'Nothing left to do in this match.'
        return GRINNING, 'Muting opponent', 'This takes 10 to 15 seconds after a match starts.'
    if state is None:
        return ASLEEP, 'Connecting', 'Waiting for the game to finish loading.'
    return READY, 'Ready', 'Your next opponent will be muted.'


def describe_event(message):
    """Turn a log message into plain words. The log file keeps the details."""
    if message.startswith('could not disable emote'):
        return "Couldn't mute, trying again"
    return EVENTS.get(message, message)


def blend(start, end, part):
    return start + (end - start) * part


def draw_face(face, paper, ink):
    """Draw the face at 4 times its size, so that it is smooth once scaled down."""
    eyes, smile, fill, cross = face
    size = FACE_SIZE * 4
    unit = size / 64  # the face is designed on a 64x64 grid
    paper, ink = (tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)) for color in (paper, ink))
    inside = tuple(round(blend(p, i, fill)) for p, i in zip(paper, ink))
    # keep the features readable halfway through the change from outlined to filled
    features = ink if fill < 0.5 else paper

    image = Image.new('RGB', (size, size), paper)
    draw = ImageDraw.Draw(image)

    def dot(x, y, radius_x, radius_y, color):
        draw.ellipse([(x - radius_x) * unit, (y - radius_y) * unit, (x + radius_x) * unit, (y + radius_y) * unit], color)

    dot(32, 32, 31, 31, ink)
    dot(32, 32, 28, 28, inside)
    for x in (22, 42):
        dot(x, 26, 4, blend(1.2, 4, eyes), features)

    # the mouth is two equal strokes on top of each other, which turn apart into an X
    half_width = blend(9, 13, smile)
    steps = 60
    for angle in (math.radians(45 * cross), math.radians(-45 * cross)):
        for step in range(steps + 1):
            across = step / steps * 2 - 1
            x, y = half_width * across, smile * 7 * (0.6 - across ** 2)
            turned_x = x * math.cos(angle) - y * math.sin(angle)
            turned_y = x * math.sin(angle) + y * math.cos(angle)
            dot(32 + turned_x, 41 + cross + turned_y, 2, 2, features)
    return image


def animations_enabled():
    enabled = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value)


class Worker(threading.Thread):
    """Runs the emote disabler in the background so the window stays responsive."""

    def __init__(self):
        super().__init__(daemon=True)
        self.bot = main.Main()
        self.enabled = True
        self.wake = threading.Event()

    def run(self):
        while True:
            if not self.enabled:
                self.wake.wait()
                # matches may have come and gone while paused, so forget the old state
                self.bot = main.Main()
            self.wake.clear()
            try:
                delay = self.bot.step()
            except Exception:
                logging.exception('unexpected error')
                delay = main.POLL_INTERVAL
            self.wake.wait(delay)

    def toggle(self):
        self.enabled = not self.enabled
        logging.info('resumed' if self.enabled else 'paused')
        if self.enabled:
            self.wake.set()


class QueueHandler(logging.Handler):
    """Hands events over to the window, since tkinter must only be used from its own thread."""

    def __init__(self):
        super().__init__()
        self.events = queue.SimpleQueue()

    def emit(self, record):
        self.events.put((time.strftime('%H:%M', time.localtime(record.created)), record.getMessage()))


class Window:
    def __init__(self, root, worker, events, log_file):
        self.root = root
        self.worker = worker
        self.events = events
        self.recent = deque(maxlen=EVENT_COUNT)
        self.theme = None
        self.face = self.target_face = ASLEEP
        self.animation = None

        root.title(TITLE)
        root.configure(fg_color=PAPER)
        root.resizable(False, False)
        frozen = getattr(sys, 'frozen', False)
        root.iconbitmap(default=sys.executable if frozen else str(Path(__file__).with_name('icon.ico')))

        # the newer Segoe comes with Windows 11
        installed = font.families(root)
        display = 'Segoe UI Variable Display' if 'Segoe UI Variable Display' in installed else 'Segoe UI'
        text = 'Segoe UI Variable Text' if 'Segoe UI Variable Text' in installed else 'Segoe UI'

        self.face_label = ctk.CTkLabel(root, text='')
        self.face_label.pack(pady=(20, 14))
        self.title = ctk.CTkLabel(root, text='', text_color=INK, font=(display, 25, 'bold'))
        self.title.pack()
        self.details = ctk.CTkLabel(root, text='', text_color=SUBTLE, font=(text, 13), width=360, height=40, anchor='n')
        self.details.pack(pady=(4, 12))

        self.button = ctk.CTkButton(
            root, text='', width=132, height=38, corner_radius=19, border_width=2, border_color=INK,
            font=(text, 14, 'bold'), command=self.toggle,
        )
        self.button.pack()
        root.bind('<space>', lambda event: self.toggle())

        history = ctk.CTkFrame(root, fg_color='transparent')
        history.pack(fill='x', padx=40, pady=(26, 0))
        history.grid_columnconfigure(1, weight=1)
        self.rows = []
        for row in range(EVENT_COUNT):
            labels = [ctk.CTkLabel(history, text='', height=24, anchor='w', font=(text, 13)) for _ in range(2)]
            labels[0].configure(text_color=SUBTLE, width=52)
            labels[0].grid(row=row, column=0, sticky='w')
            labels[1].grid(row=row, column=1, sticky='w')
            self.rows.append(labels)

        ctk.CTkButton(
            root, text='Open log file', width=100, height=28, corner_radius=14, fg_color='transparent',
            hover_color=HOVER, text_color=SUBTLE, font=(text, 12), command=lambda: os.startfile(log_file),
        ).pack(pady=(10, 14))
        self.refresh()

    def toggle(self):
        self.worker.toggle()
        self.show_status()

    def show_status(self):
        bot = self.worker.bot
        face, title, details = describe(self.worker.enabled, bot.state, bot.muted)
        self.title.configure(text=title)
        self.details.configure(text=details)
        if self.worker.enabled:
            self.button.configure(text='Pause', fg_color=PAPER, hover_color=HOVER, text_color=INK)
        else:
            self.button.configure(text='Resume', fg_color=INK, hover_color=INK_HOVER, text_color=PAPER)
        if face != self.target_face:
            self.change_face(face)

    def show_theme(self):
        """Follow the Windows theme with the parts that do not do it by themselves."""
        theme = 1 if ctk.get_appearance_mode() == 'Dark' else 0
        if theme == self.theme:
            return
        self.theme = theme
        self.show_face(self.face)
        # black and white are the same in RGB and in the BGR order Windows expects
        color = ctypes.c_int(int(PAPER[theme][1:], 16))
        hwnd = int(self.root.wm_frame(), 16)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(color), 4)

    def show_face(self, face):
        self.face = face
        image = draw_face(face, PAPER[self.theme], INK[self.theme])
        self.face_label.configure(image=ctk.CTkImage(image, size=(FACE_SIZE, FACE_SIZE)))

    def change_face(self, face):
        if self.animation:
            self.root.after_cancel(self.animation)
            self.animation = None
        self.target_face = face
        if animations_enabled():
            self.animate_face(self.face, 1)
        else:
            self.show_face(face)

    def animate_face(self, start, frame):
        part = 1 - (1 - frame / FACE_FRAMES) ** 3  # fast at first, then settles
        self.show_face(tuple(blend(a, b, part) for a, b in zip(start, self.target_face)))
        self.animation = None
        if frame < FACE_FRAMES:
            self.animation = self.root.after(FRAME_MS, self.animate_face, start, frame + 1)

    def show_events(self):
        while not self.events.empty():
            moment, message = self.events.get()
            self.recent.appendleft((moment, describe_event(message)))
        for index, (labels, event) in enumerate(zip(self.rows, self.recent)):
            for label, value in zip(labels, event):
                label.configure(text=value)
            labels[1].configure(text_color=SUBTLE if index else INK)

    def refresh(self):
        self.show_theme()
        self.show_status()
        if not self.events.empty():
            self.show_events()
        self.root.after(REFRESH_MS, self.refresh)


def show_running_window():
    hwnd = win32gui.FindWindow(None, TITLE)
    if hwnd:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)


def run():
    instance = main.acquire_single_instance()  # held until the process exits
    if instance is None:
        show_running_window()
        return

    # the .exe can be started from anywhere, so the log needs a fixed, writable place
    folder = Path(os.environ['LOCALAPPDATA']) / 'RuneterraEmoteDisabler'
    folder.mkdir(exist_ok=True)
    log_file = folder / 'log.txt'
    handler = QueueHandler()
    main.setup_logging(log_file, handler)
    logging.info('starting')

    root = ctk.CTk()
    worker = Worker()
    Window(root, worker, handler.events, log_file)
    worker.start()
    root.mainloop()


if __name__ == '__main__':
    run()
