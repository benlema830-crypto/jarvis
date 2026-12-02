"""A timelapse from the room camera: a picture every twenty seconds until told to stop, then one video.

For watching something get built in the room (a desk, say): "start a timelapse" when the work begins, "stop the
timelapse" when it is done. The video is saved in the owner's Videos folder and sent to their Telegram. An hour of
work is about seven seconds of video. It stops itself after eight hours, and carries on after a Jarvis restart.
"""
import datetime
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import room_camera

EVERY = 20          # seconds between pictures
MAX_HOURS = 8
FPS = 24
FOLDER = room_camera.FOLDER / 'timelapse'
RUNNING = FOLDER / 'running.json'
VIDEOS = Path.home() / 'Videos'

_lock = threading.Lock()
_stop = threading.Event()
_thread = None


def _running():
    try:
        state = json.loads(RUNNING.read_text(encoding='utf-8'))
        return state if isinstance(state, dict) and 'started' in state else None
    except (OSError, ValueError):
        return None


def _frames():
    return sorted(FOLDER.glob('frame-*.jpg'))


def _clock(at):
    return datetime.datetime.fromtimestamp(at).strftime('%I:%M %p').lstrip('0')


def status():
    state = _running()
    if not state:
        return "No timelapse is running."
    return (f"A timelapse of the '{state['view']}' aim has been running since {_clock(state['started'])}, "
            f"{len(_frames())} pictures so far.")


def start(view=''):
    """Begin a timelapse of one aim. The first picture is taken at once, so a camera that can't see says so now."""
    import home_assistant
    view = (view or 'room').strip().lower()
    if view not in room_camera.VIEWS:
        return f"A timelapse takes one of the camera's aims: {', '.join(room_camera.VIEWS)}. '{view}' isn't one."
    with _lock:
        if _running():
            return status() + " Stop it before starting another."
        try:
            first = room_camera.jpeg(view)
        except home_assistant.HomeError as e:
            return f"NOT STARTED: {e}"
        FOLDER.mkdir(parents=True, exist_ok=True)
        for old in _frames():
            old.unlink(missing_ok=True)
        (FOLDER / 'frame-00000.jpg').write_bytes(first)
        state = {'started': time.time(), 'view': view}
        RUNNING.write_text(json.dumps(state), encoding='utf-8')
        _run(state)
    return (f"Started: a picture of the '{view}' aim every {EVERY} seconds, for up to {MAX_HOURS} hours. On "
            "\"stop the timelapse\" the video is made, saved in Videos and sent to Telegram.")


def _run(state):
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(state,), daemon=True, name='room-timelapse')
    _thread.start()


def _loop(state):
    count = len(_frames())
    while not _stop.wait(EVERY):
        if time.time() - state['started'] > MAX_HOURS * 3600:
            print(f"(room timelapse: {_finish(state)})", flush=True)
            return
        try:
            data = room_camera.jpeg(state['view'])
        except Exception:
            continue    # privacy mode or the Pi is away: a gap in the video, not the end of it
        (FOLDER / f'frame-{count:05d}.jpg').write_bytes(data)
        count += 1


def stop():
    """End the timelapse and make the video."""
    with _lock:
        state = _running()
        if not state:
            return "No timelapse is running."
        _stop.set()
        if _thread is not None and _thread is not threading.current_thread():
            _thread.join(40)
        return _finish(state)


def build(frames, path, fps):
    """The pictures as one MP4. Replaced in tests."""
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError("ffmpeg isn't installed, and it makes the video")
    path.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run([ffmpeg, '-y', '-loglevel', 'error', '-framerate', str(fps), '-i',
                           str(frames[0].parent / 'frame-%05d.jpg'), '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2',
                           '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                           '-movflags', '+faststart', str(path)], capture_output=True, text=True, timeout=600,
                          stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    if done.returncode or not path.is_file():
        raise RuntimeError("ffmpeg couldn't make the video")


def _finish(state):
    frames = _frames()
    RUNNING.unlink(missing_ok=True)
    minutes = max(1, round((time.time() - state['started']) / 60))
    if len(frames) < 8:
        for frame in frames:
            frame.unlink(missing_ok=True)
        return (f"Stopped after {minutes} minute{'s' if minutes != 1 else ''} and {len(frames)} pictures: too "
                "few to make a video. It needs about three minutes.")
    fps = min(FPS, max(2, len(frames) // 5))   # a short one is slowed down, so it still lasts a few seconds
    path = VIDEOS / f"Room timelapse {datetime.datetime.fromtimestamp(state['started']):%Y-%m-%d %H%M}.mp4"
    try:
        build(frames, path, fps)
    except Exception as e:
        return (f"Stopped after {minutes} minutes, but NOT DONE: {e}. The {len(frames)} pictures are kept in "
                f"{FOLDER}.")
    for frame in frames:
        frame.unlink(missing_ok=True)
    try:
        sent = " " + room_camera._send(path, f"The room timelapse, sir: {minutes} minutes in {len(frames) // fps} seconds.")
    except Exception:
        sent = " It couldn't be sent to Telegram."
    return (f"Stopped after {minutes} minutes. The video is {len(frames) // fps} seconds long, saved as "
            f"{path}.{sent}")


def resume():
    """After a Jarvis restart: carry on with a timelapse that was running. True when one was."""
    state = _running()
    if not state:
        return False
    _run(state)   # past the eight hours, its first step is to finish
    return True
