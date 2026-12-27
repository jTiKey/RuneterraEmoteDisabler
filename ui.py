import logging
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path

import win32con
import win32gui

import main

TITLE = 'Runeterra Emote Disabler'
REFRESH_MS = 300
MAX_LOG_LINES = 200

BACKGROUND = '#16191f'
PANEL = '#1f232b'
BUTTON = '#2d333e'
BUTTON_ACTIVE = '#3a4250'
TEXT = '#eceef2'
SUBTLE = '#a3abb8'
GREEN = '#4cc38a'
AMBER = '#e5b454'
GREY = '#7d8593'


def describe(enabled, state, muted):
    """Return (color, title, details) for the current status."""
    if not enabled:
        return GREY, 'Paused', "Opponents won't be muted until you resume."
    if state == main.OFF:
        return GREY, 'Waiting for the game', 'Start Legends of Runeterra whenever you like.'
    if state == main.IN_PROGRESS:
        if muted:
            return GREEN, 'Opponent muted', 'Nothing left to do in this match.'
        return AMBER, 'Muting opponent', 'This takes 10 to 15 seconds after a match starts.'
    if state is None:
        return AMBER, 'Connecting', 'Waiting for the game to finish loading.'
    return GREEN, 'Ready', 'Your next opponent will be muted.'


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
    """Hands log lines over to the window, since tkinter must only be used from its own thread."""

    def __init__(self):
        super().__init__()
        self.lines = queue.SimpleQueue()

    def emit(self, record):
        self.lines.put(self.format(record))


class Window:
    def __init__(self, root, worker, lines):
        self.root = root
        self.worker = worker
        self.lines = lines

        root.title(TITLE)
        root.configure(bg=BACKGROUND, padx=18, pady=16)
        root.resizable(False, False)
        if getattr(sys, 'frozen', False):
            root.iconbitmap(default=sys.executable)

        header = tk.Frame(root, bg=BACKGROUND)
        header.pack(fill='x')
        self.dot = tk.Label(header, text='●', bg=BACKGROUND, font=('Segoe UI', 15))
        self.dot.pack(side='left', padx=(0, 8))
        self.title = tk.Label(header, bg=BACKGROUND, fg=TEXT, font=('Segoe UI Semibold', 15))
        self.title.pack(side='left')
        self.button = tk.Button(
            header, width=9, command=self.toggle, relief='flat', bd=0, pady=5, cursor='hand2',
            bg=BUTTON, fg=TEXT, activebackground=BUTTON_ACTIVE, activeforeground=TEXT, font=('Segoe UI', 10),
        )
        self.button.pack(side='right')

        self.details = tk.Label(root, bg=BACKGROUND, fg=SUBTLE, font=('Segoe UI', 10), anchor='w')
        self.details.pack(fill='x', pady=(4, 14))

        self.log = tk.Text(
            root, width=52, height=9, state='disabled', wrap='word', relief='flat', padx=12, pady=10,
            bg=PANEL, fg=SUBTLE, font=('Segoe UI', 9), highlightthickness=0, spacing3=3,
        )
        self.log.pack(fill='both')
        self.refresh()

    def toggle(self):
        self.worker.toggle()
        self.show_status()

    def show_status(self):
        bot = self.worker.bot
        color, title, details = describe(self.worker.enabled, bot.state, bot.muted)
        self.dot.config(fg=color)
        self.title.config(text=title)
        self.details.config(text=details)
        self.button.config(text='Pause' if self.worker.enabled else 'Resume')

    def show_log(self):
        self.log.config(state='normal')
        while not self.lines.empty():
            self.log.insert('end', self.lines.get() + '\n')
        extra = int(self.log.index('end-1c').split('.')[0]) - 1 - MAX_LOG_LINES
        if extra > 0:
            self.log.delete('1.0', f'{extra + 1}.0')
        self.log.config(state='disabled')
        self.log.see('end')

    def refresh(self):
        self.show_status()
        if not self.lines.empty():
            self.show_log()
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
    handler = QueueHandler()
    main.setup_logging(folder / 'log.txt', handler)
    handler.setFormatter(logging.Formatter('%(asctime)s   %(message)s', '%H:%M:%S'))
    logging.info('starting')

    root = tk.Tk()
    worker = Worker()
    Window(root, worker, handler.lines)
    worker.start()
    root.mainloop()


if __name__ == '__main__':
    run()
